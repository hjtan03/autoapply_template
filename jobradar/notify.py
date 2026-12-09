import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .util import http_json


def _age(posted_at):
    if not posted_at:
        return "date unknown"
    h = (time.time() - posted_at) / 3600
    return f"{int(h)}h ago" if h < 48 else f"{int(h / 24)}d ago"


def _verdict(row):
    try:
        return json.loads(row["verdict"] or "{}")
    except (TypeError, ValueError):
        return {}


def _flags(row):
    try:
        return json.loads(row["flags"] or "[]")
    except (TypeError, ValueError):
        return []


def render_line(row, repo_url=None):
    v = _verdict(row)
    parts = [f"**{row['score']}** · [{row['company']} — {row['title']}]({row['url']})",
             f"{row['location'] or 'location n/a'} · {_age(row['posted_at'])} · `{row['key']}`"]
    if v.get("why"):
        parts.append("✅ " + "; ".join(v["why"]))
    if v.get("gaps"):
        parts.append("⚠️ " + "; ".join(v["gaps"]))
    flags = _flags(row)
    s = v.get("sponsorship_or_clearance")
    if flags or (s and s not in ("none mentioned", "unchecked")):
        parts.append("🚩 " + (s if s and s not in ("none mentioned", "unchecked") else ", ".join(flags)))
    if v.get("angle"):
        angle = v["angle"].removeprefix("Lead with the ").removeprefix("Lead with ").strip()
        parts.append("🎯 Lead with: " + angle[:1].upper() + angle[1:])
    if row["tailored_path"] and repo_url:
        parts.append(f"📝 [Tailored draft]({repo_url}/blob/main/{row['tailored_path']})")
    return "\n".join(parts)


def _embed(r, repo_url):
    body = render_line(r, repo_url).split("\n", 1)[1]
    return {
        "title": f"{r['score']} · {r['company']} — {r['title']}"[:256],
        "url": r["url"],
        "description": body[:1500],
        "color": 0x2E9E5B if r["score"] >= 85 else 0xD9A21B if r["score"] >= 75 else 0x7A7A7A,
    }


def _embed_size(e):
    return len(e["title"]) + len(e["description"])


def send_discord(webhook, rows, repo_url):
    # Discord limits: <= 10 embeds per message AND <= 6000 chars across all embeds in a message.
    batches, cur, size = [], [], 0
    for r in rows:
        e = _embed(r, repo_url)
        n = _embed_size(e)
        if cur and (len(cur) == 10 or size + n > 5500):
            batches.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += n
    if cur:
        batches.append(cur)
    for i, embeds in enumerate(batches):
        body = {"embeds": embeds}
        if i == 0:
            body["content"] = "New matches"
        http_json(webhook, method="POST", body=body)
        time.sleep(1)


def send_slack(webhook, rows, repo_url):
    for i in range(0, len(rows), 20):
        text = "\n\n".join(render_line(r, repo_url).replace("**", "*") for r in rows[i:i + 20])
        http_json(webhook, method="POST", body={"text": text})


def write_digest(rows, digest_dir="digests", repo_url=None):
    if not rows:
        return None
    Path(digest_dir).mkdir(exist_ok=True)
    now = datetime.now(timezone.utc)
    path = Path(digest_dir) / f"{now:%Y-%m-%d}.md"
    new = not path.exists()
    with path.open("a") as f:
        if new:
            f.write(f"# Job radar — {now:%Y-%m-%d}\n")
        f.write(f"\n## Run at {now:%H:%M} UTC — {len(rows)} new matches\n\n")
        for r in rows:
            f.write("- " + render_line(r, repo_url).replace("\n", "\n  ") + "\n")
    return str(path)


def notify(rows):
    if not rows:
        return []
    repo = os.environ.get("GITHUB_REPOSITORY")
    repo_url = f"https://github.com/{repo}" if repo else None
    sent = []
    for name, env, fn in (("discord", "DISCORD_WEBHOOK_URL", send_discord),
                          ("slack", "SLACK_WEBHOOK_URL", send_slack)):
        if os.environ.get(env):
            try:  # a notification failure must never lose the run's scoring work
                fn(os.environ[env], rows, repo_url)
                sent.append(name)
            except Exception as e:
                print(f"  {name} notify failed: {e}", flush=True)
    d = write_digest(rows, repo_url=repo_url)
    if d:
        sent.append(d)
    return sent