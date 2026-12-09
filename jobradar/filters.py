import re
import time

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
    "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY",
    "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY", "DC",
}
US_STATE_NAMES = (
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|"
    "idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|"
    "minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|"
    "new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|"
    "south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|"
    "wisconsin|wyoming"
)
US_CITIES = (
    "san francisco|new york|nyc|seattle|austin|boston|chicago|los angeles|palo alto|mountain view|"
    "menlo park|sunnyvale|san jose|san mateo|redwood city|santa clara|cupertino|denver|atlanta|"
    "bay area|silicon valley|brooklyn|cambridge, ma|evanston|pittsburgh|san diego|irvine|"
    "hawthorne|costa mesa|el segundo|arlington|reston|raleigh|durham|miami|dallas|houston|"
    "salt lake|portland|philadelphia|washington, dc|washington dc"
)
_US = re.compile(
    rf"\b(united states|usa|u\.s\.a?\.?|us|{US_STATE_NAMES}|{US_CITIES})\b", re.I
)
_STATE_ABBR = re.compile(r",\s*([A-Z]{2})\b")
_REMOTE = re.compile(r"\bremote\b", re.I)
_NON_US = re.compile(
    r"\b(canada|toronto|vancouver|montreal|uk|united kingdom|london|ireland|dublin|germany|berlin|"
    r"munich|france|paris|netherlands|amsterdam|spain|madrid|poland|warsaw|india|bangalore|bengaluru|"
    r"hyderabad|pune|singapore|japan|tokyo|australia|sydney|israel|tel aviv|brazil|mexico|"
    r"switzerland|zurich|emea|apac|latam|europe|korea|seoul|taiwan|china|philippines|romania|"
    r"portugal|lisbon|sweden|stockholm|denmark|copenhagen|argentina|colombia)\b",
    re.I,
)

# "3+ years", "3-5 years", "at least 3 years", "minimum of 3 years", "3 or more years"
_YOE = re.compile(
    r"(?:at least|minimum(?: of)?|min\.?)?\s*(\d{1,2})\s*(?:\+|\s*(?:-|–|to)\s*\d{1,2}|\s*or more)?\s*"
    r"(?:\+\s*)?years?(?:'|’)?",
    re.I,
)
_EXP = re.compile(r"experience|industry|professional|working|software|engineering|develop", re.I)
_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_YOE_WORD = re.compile(r"\b(one|two|three|four|five|six|seven|eight)\s*(?:\+|or more)?\s*years?", re.I)


def compile_all(patterns):
    return [re.compile(p, re.I) for p in patterns]


class Filters:
    def __init__(self, cfg):
        self.include = compile_all(cfg["title_include"])
        self.exclude = compile_all(cfg["title_exclude"])
        self.flags = compile_all(cfg.get("flag_patterns", []))
        self.drops = compile_all(cfg.get("drop_patterns", []))
        self.max_yoe = cfg.get("max_years_experience", 2)
        self.loc_mode = cfg.get("locations", "us")
        self.max_age = cfg.get("max_age_days", 0)

    # cheap checks: no description needed
    def title_ok(self, title):
        return any(p.search(title) for p in self.include) and not any(p.search(title) for p in self.exclude)

    def location_ok(self, loc):
        if self.loc_mode == "any" or not loc.strip():
            return True
        if _US.search(loc) or any(s in US_STATES for s in _STATE_ABBR.findall(loc)):
            return True
        if _REMOTE.search(loc) and not _NON_US.search(loc):
            return True  # plain "Remote" — keep, scorer/human decides
        return False

    def fresh(self, posted_at, now=None):
        if not self.max_age or not posted_at:
            return True
        return (now or time.time()) - posted_at <= self.max_age * 86400

    def prefilter(self, job):
        if not self.title_ok(job["title"]):
            return "title"
        if not self.location_ok(job["location"]):
            return "location"
        if not self.fresh(job["posted_at"]):
            return "stale"
        return None

    # description checks
    def postfilter(self, job):
        desc = job.get("description") or ""
        yoe = min_years(desc)
        job["min_yoe"] = yoe
        if yoe is not None and yoe > self.max_yoe:
            return "experience"
        if any(p.search(desc) for p in self.drops):
            return "dropped_pattern"
        flags = sorted({p.pattern for p in self.flags if p.search(desc)})
        if (job.get("meta") or {}).get("sponsorship") in ("U.S. Citizenship is Required", "Does Not Offer Sponsorship"):
            flags.append(job["meta"]["sponsorship"])
        job["flags"] = flags
        return None


def min_years(text):
    """Smallest 'N years' requirement that appears near experience language. None if none found."""
    if not text:
        return None
    found = []
    for m in list(_YOE.finditer(text)) + list(_YOE_WORD.finditer(text)):
        raw = m.group(1)
        n = _WORDNUM.get(raw.lower()) if not raw.isdigit() else int(raw)
        if n is None or n == 0 or n > 15:
            continue
        window = text[max(0, m.start() - 80): m.end() + 80]
        if not _EXP.search(window):
            continue
        # skip company boilerplate like "for over 20 years" / "founded 10 years ago"
        if re.search(r"(founded|ago|history|over the (past|last)|for over|company|our)\s*$",
                     text[max(0, m.start() - 25): m.start()], re.I):
            continue
        found.append(n)
    return min(found) if found else None
