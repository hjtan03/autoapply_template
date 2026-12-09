"""Job sources. Each returns a list of normalized job dicts:

    key, source, company, title, location, url, posted_at (epoch s | None),
    description (str | None), meta (dict)
"""
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from .util import html_to_text, http_json

SIMPLIFY_URL = (
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"
)

_GH = re.compile(r"greenhouse\.io/(?:embed/job_app\?for=)?([A-Za-z0-9_-]+)(?:/jobs/(\d+))?", re.I)
_GH_JID = re.compile(r"[?&](?:gh_jid|token)=(\d+)")
_LV = re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)(?:/([0-9a-f-]{36}))?", re.I)
_AB = re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)(?:/([0-9a-f-]{36}))?", re.I)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-")
_BAD_SLUGS = {"embed", "v1", "boards", "job_app"}


def parse_ats_url(url):
    """Return (ats, slug, job_id|None) for a Greenhouse/Lever/Ashby URL, else None."""
    if not url:
        return None
    m = _GH.search(url)
    if m:
        slug, jid = m.group(1).lower(), m.group(2)
        if slug == "embed":  # embed/job_app?for=<slug>&token=<id>
            m2 = re.search(r"for=([A-Za-z0-9_-]+)", url)
            slug = m2.group(1).lower() if m2 else None
        if not jid:
            m3 = _GH_JID.search(url)
            jid = m3.group(1) if m3 else None
        return ("greenhouse", slug, jid) if slug and slug not in _BAD_SLUGS else None
    m = _LV.search(url)
    if m:
        return ("lever", m.group(1).lower(), m.group(2))
    m = _AB.search(url)
    if m:
        slug = m.group(1).lower()
        if _UUID.match(slug):  # board referenced by org id, not name; can't poll it
            return None
        return ("ashby", slug, m.group(2))
    return None


def canonical_key(source, url, fallback_id):
    p = parse_ats_url(url)
    if p and p[2]:
        return f"{p[0]}:{p[1]}:{p[2]}"
    return f"{source}:{fallback_id}"


def _iso(s):
    if not s:
        return None
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


# ---------------------------------------------------------------- Simplify

def fetch_simplify(categories):
    data = http_json(SIMPLIFY_URL, timeout=60) or []
    cats = {c.lower() for c in categories}
    jobs = []
    for x in data:
        if not x.get("active") or not x.get("is_visible", True):
            continue
        if cats and (x.get("category") or "").lower() not in cats:
            continue
        url = x.get("url", "")
        jobs.append({
            "key": canonical_key("simplify", url, x["id"]),
            "source": "simplify",
            "company": x.get("company_name", ""),
            "title": x.get("title", ""),
            "location": "; ".join(x.get("locations") or []),
            "url": url,
            "posted_at": x.get("date_posted"),
            "description": None,
            "meta": {"sponsorship": x.get("sponsorship"), "category": x.get("category")},
        })
    return jobs, data


def discover_companies(simplify_raw):
    """Map (ats, slug) -> company name from every ATS link in the Simplify dataset."""
    found = {}
    for x in simplify_raw:
        p = parse_ats_url(x.get("url", ""))
        if p:
            found.setdefault((p[0], p[1]), x.get("company_name") or p[1])
    return found


# ---------------------------------------------------------------- ATS boards

def fetch_greenhouse(slug, company):
    d = http_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    if d is None:
        return None
    out = []
    for j in d.get("jobs", []):
        out.append({
            "key": f"greenhouse:{slug}:{j['id']}",
            "source": "greenhouse",
            "company": company,
            "title": j.get("title", ""),
            "location": (j.get("location") or {}).get("name", ""),
            "url": j.get("absolute_url", ""),
            "posted_at": _iso(j.get("first_published")) or _iso(j.get("updated_at")),
            "description": None,  # fetched lazily for jobs that pass cheap filters
            "meta": {"slug": slug, "id": j["id"]},
        })
    return out


def greenhouse_detail(slug, job_id):
    d = http_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}")
    return html_to_text((d or {}).get("content", ""))


def fetch_lever(slug, company):
    d = http_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    if d is None or not isinstance(d, list):
        return None
    out = []
    for j in d:
        cats = j.get("categories") or {}
        if "intern" in (cats.get("commitment") or "").lower():
            continue
        parts = [j.get("descriptionPlain") or html_to_text(j.get("description"))]
        for lst in j.get("lists") or []:
            parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        parts.append(j.get("additionalPlain") or "")
        loc = cats.get("location") or ""
        if j.get("workplaceType") == "remote" and "remote" not in loc.lower():
            loc = f"{loc} (Remote)".strip()
        out.append({
            "key": f"lever:{slug}:{j['id']}",
            "source": "lever",
            "company": company,
            "title": j.get("text", ""),
            "location": loc,
            "url": j.get("hostedUrl", ""),
            "posted_at": int(j["createdAt"] / 1000) if j.get("createdAt") else None,
            "description": "\n\n".join(p for p in parts if p).strip(),
            "meta": {"team": cats.get("team")},
        })
    return out


def fetch_ashby(slug, company):
    d = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    if d is None:
        return None
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False or (j.get("employmentType") or "").lower() == "intern":
            continue
        locs = [j.get("location") or ""] + [
            (s.get("location") or "") for s in j.get("secondaryLocations") or []
        ]
        loc = "; ".join(l for l in locs if l)
        if j.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)".strip()
        comp = (j.get("compensation") or {}).get("compensationTierSummary")
        out.append({
            "key": f"ashby:{slug}:{j.get('id') or j.get('jobUrl')}",
            "source": "ashby",
            "company": company,
            "title": j.get("title", ""),
            "location": loc,
            "url": j.get("jobUrl") or j.get("applyUrl", ""),
            "posted_at": _iso(j.get("publishedAt")),
            "description": j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
            "meta": {"comp": comp},
        })
    return out


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby}


def fetch_boards(companies, max_workers=16):
    """companies: {(ats, slug): name}. Returns (jobs, missing_boards, errors)."""
    jobs, missing, errors = [], [], []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(FETCHERS[ats], slug, name): (ats, slug) for (ats, slug), name in companies.items()}
        for f in as_completed(futs):
            ats, slug = futs[f]
            try:
                res = f.result()
            except Exception as e:  # one bad board never kills the run
                errors.append(f"{ats}:{slug}: {e}")
                continue
            if res is None:
                missing.append(f"{ats}:{slug}")
            else:
                jobs.extend(res)
    return jobs, missing, errors
