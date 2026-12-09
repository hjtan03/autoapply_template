"""job-radar CLI.

  python -m jobradar run [--dry-run]          fetch, filter, score, alert
  python -m jobradar top [--days 7] [--min 70] best recent matches
  python -m jobradar show <key>               full details for one job (key or unique fragment)
  python -m jobradar tailor <key>             tailored resume edits + outreach drafts -> tailored/
  python -m jobradar mark <key> <status> [note]  status: applied|referred|oa|interview|offer|rejected|skip
  python -m jobradar open [--min 75] [--n 10]  open top unapplied matches in browser tabs
  python -m jobradar tracker                  your pipeline by status (+ writes tracker.csv)
  python -m jobradar stats                    funnel numbers from the last runs
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

from . import llm, pipeline, tailor
from .store import Store

STATUSES = ["applied", "referred", "oa", "interview", "offer", "rejected", "ghosted", "skip"]
STATUS_FILE = Path("tracker/status.csv")


def one(store, key):
    rows = store.get(key)
    if not rows:
        sys.exit(f"no job matches {key!r}")
    if len(rows) > 1:
        exact = [r for r in rows if r["key"] == key]
        if exact:
            return exact[0]
        sys.exit("ambiguous, matches:\n" + "\n".join(f"  {r['key']}  {r['company']} — {r['title']}" for r in rows[:15]))
    return rows[0]


def load_status():
    latest = {}
    if STATUS_FILE.exists():
        for r in csv.DictReader(STATUS_FILE.open()):
            latest[r["key"]] = r
    return latest


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jobradar", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--db", default="jobs.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--dry-run", action="store_true")
    t = sub.add_parser("top"); t.add_argument("--days", type=int, default=7); t.add_argument("--min", type=int, default=65)
    s = sub.add_parser("show"); s.add_argument("key")
    tl = sub.add_parser("tailor"); tl.add_argument("key")
    m = sub.add_parser("mark"); m.add_argument("key"); m.add_argument("status", choices=STATUSES); m.add_argument("note", nargs="*")
    o = sub.add_parser("open"); o.add_argument("--min", type=int, default=75); o.add_argument("--n", type=int, default=10)
    sub.add_parser("tracker")
    sub.add_parser("stats")
    a = ap.parse_args(argv)

    if a.cmd == "run":
        pipeline.run(a.config, a.db, dry_run=a.dry_run)
        return
    store = Store(a.db)
    status = load_status()

    if a.cmd == "top":
        for r in store.top(limit=60, min_score=a.min, since=int(time.time()) - a.days * 86400):
            st = status.get(r["key"], {}).get("status", "")
            print(f"{r['score']:>3}  {st:<9} {r['company'][:22]:<22} {r['title'][:50]:<50} {r['key']}")
    elif a.cmd == "show":
        r = one(store, a.key)
        print(json.dumps({k: r[k] for k in r.keys() if k != "description"}, indent=2, default=str))
        print("\n" + (r["description"] or "(no description)"))
    elif a.cmd == "tailor":
        if not llm.available():
            sys.exit("set ANTHROPIC_API_KEY first")
        cfg = pipeline.load_config(a.config)
        r = one(store, a.key)
        path = tailor.tailor(r, pipeline.read(cfg["scoring"]["resume_file"]), cfg["tailoring"]["model"])
        store.set_tailored(r["key"], path); store.commit()
        print(path)
    elif a.cmd == "mark":
        r = one(store, a.key)
        STATUS_FILE.parent.mkdir(exist_ok=True)
        new = not STATUS_FILE.exists()
        with STATUS_FILE.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["key", "status", "date", "company", "title", "note"])
            w.writerow([r["key"], a.status, time.strftime("%Y-%m-%d"), r["company"], r["title"], " ".join(a.note)])
        print(f"{r['company']} — {r['title']}: {a.status}")
    elif a.cmd == "tracker":
        by = {}
        for k, v in status.items():
            by.setdefault(v["status"], []).append(v)
        with open("tracker.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["status", "date", "company", "title", "note", "key"])
            for st in STATUSES:
                for v in by.get(st, []):
                    w.writerow([st, v["date"], v["company"], v["title"], v["note"], v["key"]])
        for st in STATUSES:
            if by.get(st):
                print(f"\n{st.upper()} ({len(by[st])})")
                for v in by[st]:
                    print(f"  {v['date']}  {v['company']} — {v['title']}  {v['note']}")
        sent = [v for v in status.values() if v["status"] not in ("skip",)]
        resp = [v for v in sent if v["status"] in ("oa", "interview", "offer", "rejected")]
        if sent:
            print(f"\nresponse rate: {len(resp)}/{len(sent)} = {100 * len(resp) / len(sent):.0f}%  (tracker.csv written)")
    elif a.cmd == "stats":
        for row in store.db.execute("SELECT stage, COUNT(*) FROM jobs GROUP BY stage ORDER BY 2 DESC"):
            print(f"{row[1]:>7}  {row[0]}")
        print("\nlast runs:")
        for row in store.db.execute("SELECT * FROM runs ORDER BY started DESC LIMIT 8"):
            print(f"  {time.strftime('%m-%d %H:%M', time.localtime(row['started']))}  fetched={row['fetched']} "
                  f"new={row['new']} alerted={row['alerted']}")
    elif a.cmd == "open":
        import webbrowser
        rows = store.db.execute(
            "SELECT * FROM jobs WHERE stage IN ('alerted','scored') AND score >= ? ORDER BY score DESC, posted_at DESC",
            (a.min,)).fetchall()
        rows = [r for r in rows if r["key"] not in status][:a.n]
        for r in rows:
            webbrowser.open_new_tab(r["url"])
            print(f"{r['score']:>3}  {r['company'][:24]:<24} {r['title'][:50]:<50} {r['key']}")
        if not rows:
            print("nothing unapplied at that score")


if __name__ == "__main__":
    main()
