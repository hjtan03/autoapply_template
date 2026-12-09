import hashlib
import json
import re
import tomllib
import urllib.parse
from pathlib import Path

from . import llm

SYSTEM = """You help one candidate apply to one job. Hard rule: NEVER invent experience, metrics, tools,
titles or dates. You may only reorder, trim, and reword what is in the resume, and surface
existing facts that match the posting's language. If the resume lacks something the posting wants, say so
in "Gaps" instead of papering over it.

Output GitHub-flavored Markdown with exactly these sections:

## Fit in one line
## Resume edits
- Which existing bullets to move to the top, which to cut for this role.
- Rewritten bullets (concise, strong action verb, measurable impact where the resume has the number;
  mirror the posting's key terms only where truthful). Show "Before -> After" for each.
- Skills line, reordered for this posting.
## Gaps
Requirements they lack, and how to address each honestly (project to mention, quick thing to learn, or ignore).
## Outreach
1. LinkedIn connection note to an engineer on the team (<= 280 characters, specific, no "I hope this finds you well").
2. Short email/DM to the hiring manager (<= 120 words): who they are, the one strongest relevant proof point,
   a concrete ask (a 15-minute chat or a referral), sign-off with the candidate's first name.
## Likely interview topics
3-5 bullets based on the posting."""


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def _schools():
    try:
        with open("config.toml", "rb") as f:
            return tomllib.load(f).get("tailoring", {}).get("schools", [])
    except (OSError, ValueError):
        return []


def people_links(company, school_terms=None):
    base = "https://www.linkedin.com/search/results/people/?keywords="
    schools = _schools() if school_terms is None else school_terms
    q = [f"{company} software engineer"] + [f"{company} {s}" for s in schools] + [f"{company} engineering manager"]
    return [f"- [{x}]({base}{urllib.parse.quote(x)})" for x in q]


def tailor(row, resume, model, out_dir="tailored"):
    v = json.loads(row["verdict"] or "{}")
    user = (f"<resume>\n{resume}\n</resume>\n\n<posting>\nCompany: {row['company']}\nTitle: {row['title']}\n"
            f"Location: {row['location']}\n\n{(row['description'] or '')[:9000]}\n</posting>\n\n"
            f"<screen_notes>{json.dumps(v)}</screen_notes>")
    body = llm.complete(model, SYSTEM, user, max_tokens=2500)
    Path(out_dir).mkdir(exist_ok=True)
    h = hashlib.sha1(row["key"].encode()).hexdigest()[:6]
    path = Path(out_dir) / f"{slugify(row['company'])}--{slugify(row['title'])}--{h}.md"
    header = (f"# {row['company']} — {row['title']}\n\n"
              f"**Apply:** {row['url']}  \n**Score:** {row['score']}  \n**Key:** `{row['key']}`\n\n"
              f"### Find people to contact\n" + "\n".join(people_links(row["company"])) + "\n\n")
    path.write_text(header + body.strip() + "\n")
    return str(path)
