import json
import os
import re

from .util import http_json

API = "https://api.anthropic.com/v1/messages"


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def complete(model, system, user, max_tokens=1200):
    d = http_json(
        API, method="POST", timeout=120, retries=3,
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
        body={"model": model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": user}]},
    ) or {}
    blocks = d.get("content", [])
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    if d.get("stop_reason") != "end_turn" or not text:
        kinds = [b.get("type") for b in blocks]
        print(f"    llm: stop_reason={d.get('stop_reason')} blocks={kinds} "
              f"out_tokens={(d.get('usage') or {}).get('output_tokens')}", flush=True)
    return text


_SCORE = re.compile(r'"score"\s*:\s*(\d{1,3})')


def extract_json(text):
    """Parse the first JSON object in text. Tolerates ```json fences and truncated output:
    if the object is cut off, salvages the score so the job is still ranked."""
    t = re.sub(r"^```(?:json)?\s*|\s*```\s*$", "", text.strip())
    start = t.find("{")
    if start != -1:
        try:
            obj, _ = json.JSONDecoder().raw_decode(t[start:])
            return obj
        except ValueError:
            pass
    m = _SCORE.search(t)
    if m:
        return {"score": int(m.group(1)), "why": [], "gaps": ["(model output truncated)"], "truncated": True}
    raise ValueError(f"no JSON in model output: {text[:200]!r}")