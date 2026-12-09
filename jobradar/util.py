import html
import json
import re
import time
import urllib.error
import urllib.request

UA = "job-radar/1.0 (personal job search; github actions)"


def http_json(url, method="GET", body=None, headers=None, timeout=30, retries=2):
    """GET/POST returning parsed JSON. Returns None on 404. Raises on other persistent errors."""
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last = e
            if e.code in (429, 500, 502, 503, 504, 529) and attempt < retries:
                time.sleep(2 * (attempt + 1) ** 2)
                continue
            raise RuntimeError(f"HTTP {e.code} for {url}: {e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
    raise RuntimeError(f"request failed for {url}: {last}")


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")
_NL = re.compile(r"\n{3,}")


def html_to_text(s):
    if not s:
        return ""
    s = html.unescape(s)  # Greenhouse double-escapes content
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n- ", s)
    s = _TAG.sub("", s)
    s = html.unescape(s)
    s = _WS.sub(" ", s)
    return _NL.sub("\n\n", "\n".join(line.strip() for line in s.splitlines())).strip()
