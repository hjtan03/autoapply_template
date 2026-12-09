import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import llm, notify, scorer, sources, tailor
from .filters import Filters
from .store import Store

MAX_SCORE_PER_RUN = 150   # bounds API spend if a big batch lands at once; leftovers score next run
MAX_TAILOR_PER_RUN = 5


def load_config(path="config.toml"):
    with open(path, "rb") as f:
        return tomllib.load(f)


def load_companies(path):
    p = Path(path)
    if not p.exists():
        return {}
    with p.open("rb") as f:
        d = tomllib.load(f)
    return {(ats, s.lower()): s for ats in ("greenhouse", "lever", "ashby") for s in d.get(ats, [])}


def read(path, default=""):
    p = Path(path)
    return p.read_text() if p.exists() else default


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def gather(cfg):
    src = cfg["sources"]
    jobs, raw, notes = [], [], []
    if src.get("simplify", True):
        sj, raw = sources.fetch_simplify(src.get("simplify_categories", []))
        jobs += sj
        log(f"simplify: {len(sj)} active listings in chosen categories")
    if src.get("ats_boards", True):
        companies = sources.discover_companies(raw) if src.get("discover_from_simplify", True) else {}
        for k, name in load_companies(src.get("extra_companies_file", "companies.toml")).items():
            companies.setdefault(k, name)
        log(f"polling {len(companies)} ATS boards")
        bj, missing, errors = sources.fetch_boards(companies, src.get("max_workers", 16))
        jobs += bj
        log(f"boards: {len(bj)} postings, {len(missing)} boards not found, {len(errors)} errors")
        if missing:
            notes.append(f"missing boards: {', '.join(sorted(missing)[:40])}")
        for e in errors[:10]:
            log(f"  error {e}")
    # dedupe: prefer the ATS copy (has description) but keep Simplify's sponsorship info
    merged = {}
    for j in jobs:
        prev = merged.get(j["key"])
        if prev is None:
            merged[j["key"]] = j
        elif prev["source"] == "simplify" and j["source"] != "simplify":
            j["meta"] = {**prev.get("meta", {}), **j.get("meta", {})}
            merged[j["key"]] = j
        elif j["source"] == "simplify":
            prev["meta"] = {**j.get("meta", {}), **prev.get("meta", {})}
    return list(merged.values()), notes


def run(cfg_path="config.toml", db_path="jobs.db", dry_run=False):
    started = int(time.time())
    cfg = load_config(cfg_path)
    flt = Filters(cfg["filters"])
    store = Store(db_path)
    first_run = store.is_first_run()
    jobs, notes = gather(cfg)
    known = store.known_keys()
    new = [j for j in jobs if j["key"] not in known]
    log(f"{len(jobs)} unique postings, {len(new)} new" + (" (first run)" if first_run else ""))

    window = cfg["notify"].get("first_run_alert_window_days", 3) * 86400
    cands = []
    for j in new:
        reason = flt.prefilter(j)
        if reason:
            store.insert(j, f"filtered:{reason}")
        elif first_run and (not j["posted_at"] or started - j["posted_at"] > window):
            store.insert(j, "baseline")  # existed before we started watching; don't flood alerts
        else:
            cands.append(j)
    log(f"{len(cands)} passed title/location/freshness")

    # fetch Greenhouse descriptions only for survivors
    need = [j for j in cands if j["source"] == "greenhouse" and not j["description"]]
    def fill(j):
        try:
            j["description"] = sources.greenhouse_detail(j["meta"]["slug"], j["meta"]["id"])
        except Exception as e:
            log(f"  detail failed {j['key']}: {e}")
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(fill, need))

    for j in cands:
        reason = flt.postfilter(j)
        store.insert(j, f"filtered:{reason}" if reason else "candidate")
    store.commit()

    # score everything waiting (includes leftovers from previous capped runs)
    sc = cfg["scoring"]
    resume = read(sc["resume_file"])
    prefs = read(sc["preferences_file"])
    waiting = store.db.execute("SELECT * FROM jobs WHERE stage='candidate' ORDER BY posted_at DESC LIMIT ?",
                               (MAX_SCORE_PER_RUN,)).fetchall()
    use_llm = sc.get("enabled", True) and llm.available() and resume.strip() and not dry_run
    if use_llm:
        n = store.db.execute(
            """UPDATE jobs SET stage='candidate'
                WHERE stage IN ('scored','alerted') AND json_extract(verdict,'$.scorer')='keywords'""").rowcount
        if n:
            log(f"re-queued {n} keyword-scored jobs for LLM scoring")
            store.commit()
            waiting = store.db.execute(
                "SELECT * FROM jobs WHERE stage='candidate' ORDER BY posted_at DESC LIMIT ?",
                (MAX_SCORE_PER_RUN,)).fetchall()
    log(f"scoring {len(waiting)} with {'LLM ' + sc['model'] if use_llm else 'keyword fallback'}")

    def do_score(row):
        job = dict(row)
        try:
            return row["key"], (scorer.score_llm(job, resume, prefs, sc["model"]) if use_llm
                                else scorer.score_keywords(job, resume))
        except Exception as e:
            log(f"  score failed {row['key']}: {e}; using keyword fallback")
            return row["key"], scorer.score_keywords(job, resume)
    with ThreadPoolExecutor(4 if use_llm else 1) as ex:
        for key, v in ex.map(do_score, waiting):
            store.set_score(key, v["score"], v)
    store.commit()

    # alerts
    rows = store.db.execute(
        "SELECT * FROM jobs WHERE stage='scored' AND score >= ? ORDER BY score DESC, posted_at DESC LIMIT ?",
        (sc["min_score_to_alert"], cfg["notify"]["max_alerts_per_run"])).fetchall()
    tl = cfg["tailoring"]
    if tl.get("auto_tailor_min_score") and use_llm:
        for r in [r for r in rows if r["score"] >= tl["auto_tailor_min_score"]][:MAX_TAILOR_PER_RUN]:
            try:
                store.set_tailored(r["key"], tailor.tailor(r, resume, tl["model"]))
            except Exception as e:
                log(f"  tailor failed {r['key']}: {e}")
        store.commit()
        rows = [store.db.execute("SELECT * FROM jobs WHERE key=?", (r["key"],)).fetchone() for r in rows]
    sent = [] if dry_run else notify.notify(rows)
    if not dry_run:
        for r in rows:
            store.mark_alerted(r["key"])
    log(f"alerted {len(rows)} via {sent or 'nothing (dry run or no matches)'}")
    store.prune()
    store.log_run(started, len(jobs), len(new), len(rows), "; ".join(notes)[:2000])
    store.commit()
    return rows
