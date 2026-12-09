import re

from . import llm

SYSTEM = """You screen job postings for one candidate. Be a skeptical, realistic recruiter, not a cheerleader.
Score how likely this candidate is to get an interview AND how well the role matches what they want.
Calibration: 90+ = strong match, apply today; 75-89 = good match; 60-74 = plausible stretch;
below 60 = poor fit (wrong level, wrong stack, hard requirement they lack, or role they don't want).
Seniority mismatch is the most common reason to score low: if the posting really wants 3+ years, score <= 50.
Keep every "why"/"gaps" item under 15 words. Return ONLY a JSON object, no prose, no code fences:
{"score": int, "level": "new-grad|junior|mid|senior|unclear",
 "why": ["<=3 short reasons it fits"], "gaps": ["<=3 short concrete gaps or risks"],
 "sponsorship_or_clearance": "none mentioned|<quote the requirement briefly>",
 "angle": "one sentence: the single strongest point from the resume to lead with for this role"}"""


def build_prompt(job, resume, prefs):
    desc = (job.get("description") or "(no description available; judge from title/company)")[:7000]
    return (f"<candidate_resume>\n{resume}\n</candidate_resume>\n\n"
            f"<candidate_preferences>\n{prefs}\n</candidate_preferences>\n\n"
            f"<posting>\nCompany: {job['company']}\nTitle: {job['title']}\nLocation: {job['location']}\n"
            f"Detected minimum years: {job.get('min_yoe')}\n\n{desc}\n</posting>")


def score_llm(job, resume, prefs, model):
    out = llm.complete(model, SYSTEM, build_prompt(job, resume, prefs), max_tokens=2000)
    v = llm.extract_json(out)
    v["score"] = max(0, min(100, int(v.get("score", 0))))
    v["scorer"] = model
    return v


VOCAB = [
    "python", "java", "go", "golang", "rust", "c\\+\\+", "typescript", "javascript", "node", "express",
    "react", "sql", "mysql", "postgres", "redis", "kafka", "aws", "gcp", "docker", "kubernetes",
    "distributed", "backend", "api", "microservices", "machine learning", "pytorch", "llm", "robotics",
    "computer vision", "android", "kotlin",
]


def score_keywords(job, resume):
    """Crude fallback when no API key: resume/posting keyword overlap + level signals."""
    desc = (job.get("description") or "").lower() + " " + job["title"].lower()
    res = resume.lower()
    hits = [k.replace("\\", "") for k in VOCAB
            if re.search(rf"\b{k}\b", res) and re.search(rf"\b{k}\b", desc)]
    score = 55 + min(30, 4 * len(hits))
    if re.search(r"new grad|new graduate|early career|entry[- ]level|university grad|0-2 years|recent grad", desc):
        score += 10
    if job.get("min_yoe") and job["min_yoe"] >= 2:
        score -= 10
    return {"score": max(0, min(100, score)), "level": "unclear", "why": [f"keyword overlap: {', '.join(hits[:8])}"],
            "gaps": [], "sponsorship_or_clearance": "unchecked", "angle": "", "scorer": "keywords"}
