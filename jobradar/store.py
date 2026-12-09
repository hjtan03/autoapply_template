import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  key TEXT PRIMARY KEY,
  source TEXT, company TEXT, title TEXT, location TEXT, url TEXT,
  posted_at INTEGER, first_seen INTEGER,
  stage TEXT,              -- filtered:<reason> | candidate | scored | alerted
  min_yoe INTEGER, flags TEXT,
  score INTEGER, verdict TEXT,   -- verdict = JSON from scorer
  description TEXT, meta TEXT,
  alerted_at INTEGER, tailored_path TEXT
);
CREATE INDEX IF NOT EXISTS jobs_stage ON jobs(stage);
CREATE TABLE IF NOT EXISTS runs (
  started INTEGER, finished INTEGER, fetched INTEGER, new INTEGER, alerted INTEGER, notes TEXT
);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def is_first_run(self):
        return self.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0

    def known_keys(self):
        return {r[0] for r in self.db.execute("SELECT key FROM jobs")}

    def insert(self, job, stage):
        now = int(time.time())
        self.db.execute(
            """INSERT OR IGNORE INTO jobs
               (key, source, company, title, location, url, posted_at, first_seen, stage,
                min_yoe, flags, description, meta)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (job["key"], job["source"], job["company"], job["title"], job["location"], job["url"],
             job.get("posted_at"), now, stage, job.get("min_yoe"), json.dumps(job.get("flags") or []),
             job.get("description") if stage == "candidate" else None,
             json.dumps(job.get("meta") or {})),
        )

    def set_score(self, key, score, verdict):
        self.db.execute("UPDATE jobs SET score=?, verdict=?, stage='scored' WHERE key=?",
                        (score, json.dumps(verdict), key))

    def mark_alerted(self, key):
        self.db.execute("UPDATE jobs SET stage='alerted', alerted_at=? WHERE key=?", (int(time.time()), key))

    def set_tailored(self, key, path):
        self.db.execute("UPDATE jobs SET tailored_path=? WHERE key=?", (path, key))

    def get(self, key_or_prefix):
        rows = self.db.execute("SELECT * FROM jobs WHERE key=? OR key LIKE ?",
                               (key_or_prefix, f"%{key_or_prefix}%")).fetchall()
        return rows

    def top(self, limit=50, min_score=0, since=0):
        return self.db.execute(
            """SELECT * FROM jobs WHERE score >= ? AND first_seen >= ?
               ORDER BY score DESC, posted_at DESC LIMIT ?""", (min_score, since, limit)).fetchall()

    def log_run(self, started, fetched, new, alerted, notes):
        self.db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                        (started, int(time.time()), fetched, new, alerted, notes))

    def prune(self, days=60):
        """Drop descriptions of old non-matching jobs so the DB stays small in git."""
        cutoff = int(time.time()) - days * 86400
        self.db.execute("UPDATE jobs SET description=NULL WHERE first_seen < ? AND stage LIKE 'filtered:%'",
                        (cutoff,))

    def commit(self):
        self.db.commit()
