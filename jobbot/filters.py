"""Decide whether a job is in Canada/US, entry level, a relevant role, and (US) sponsorship-friendly.

All keyword lists can be extended from config.yaml (see `Filters.__init__`).
Tests with tricky cases live in tests/test_filters.py.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from functools import lru_cache

from .models import Job


def _rx(words: list[str]) -> re.Pattern:
    """Case-insensitive whole-word alternation. Longest words first so the longest phrase wins."""
    words = sorted(set(words), key=len, reverse=True)
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.I)


# ================================================================== location
#
# A location string is split into sub-locations ("Toronto, ON / Seattle, WA") and each
# sub-location into parts ("Toronto", "ON"). Addresses get more general to the right, so
# the RIGHTMOST part naming a country ("Canada", "USA", "UK") or a province/state
# ("ON", "Ontario", "WA", "Washington") decides. That is how "Vancouver, WA", "London, ON",
# "Ontario, OH", "New Brunswick, NJ" and "Denmark, WI" come out right. Well-known city
# names ("Toronto", "NYC") are only used when no part names a country or region.

CA_PROVINCES = [
    "ontario", "british columbia", "quebec", "québec", "alberta", "manitoba", "saskatchewan",
    "nova scotia", "new brunswick", "newfoundland", "labrador", "prince edward island", "yukon",
    "northwest territories", "nunavut",
]
CA_ABBR = {"ON", "BC", "QC", "AB", "MB", "SK", "NS", "NB", "NL", "PE", "PEI", "YT", "NT", "NU"}
# Only cities that are not better known as US/UK places ("London", "Cambridge" and
# "Victoria" need a province next to them; bare "Vancouver"/"Waterloo" mean Canada).
CA_CITIES = [
    "toronto", "greater toronto area", "gta", "montreal", "montréal", "vancouver", "ottawa",
    "calgary", "edmonton", "waterloo", "kitchener", "mississauga", "markham", "burnaby",
    "richmond hill", "halifax", "winnipeg", "quebec city", "québec city", "guelph", "oakville",
    "brampton", "vaughan", "regina", "saskatoon", "fredericton", "moncton", "st. john's",
    "laval", "gatineau", "kelowna", "kanata", "north york", "scarborough", "etobicoke",
    "thornhill", "pickering", "oshawa", "sherbrooke", "longueuil",
]
US_STATES = [
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware",
    "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky",
    "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
    "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey", "new mexico",
    "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont",
    "virginia", "washington", "west virginia", "wisconsin", "wyoming", "district of columbia",
    "puerto rico",
]
US_ABBR = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ "
    "NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR".split())
US_CITIES = [
    "san francisco", "new york city", "nyc", "manhattan", "brooklyn", "seattle", "austin",
    "boston", "chicago", "los angeles", "san jose", "mountain view", "palo alto", "menlo park",
    "sunnyvale", "redmond", "bellevue", "cupertino", "santa clara", "atlanta", "denver", "dallas",
    "houston", "miami", "pittsburgh", "philadelphia", "washington dc", "washington d.c",
    "san diego", "raleigh", "salt lake city", "phoenix", "minneapolis", "detroit", "nashville",
    "boulder", "irvine", "bay area", "sf bay area", "silicon valley", "jersey city", "ann arbor",
    "long island", "san mateo", "redwood city", "south san francisco", "oakland", "berkeley",
]
# UK cities that aren't better known elsewhere. Bare "London" means the UK ("London, ON" is
# caught first by the province). Left out: Cambridge, Reading, York, Warwick (US/Canada twins).
UK_CITIES = [
    "london", "greater london", "canary wharf", "manchester", "edinburgh", "glasgow", "bristol",
    "leeds", "birmingham", "belfast", "cardiff", "oxford", "milton keynes", "sheffield",
    "nottingham", "liverpool", "newcastle upon tyne", "brighton", "leicester", "coventry",
    "southampton", "aberdeen", "dundee", "swansea", "guildford", "slough", "bath, uk",
]
# Country words. The short codes "CAN"/"US"/"U.S." are case-sensitive so that "can"/"us"
# in prose ("Remote, can be anywhere") don't count. "North America" is treated as US.
RX_CA_COUNTRY = re.compile(r"\b(?i:canada)\b|\bCAN\b")
RX_US_COUNTRY = re.compile(r"\b(?i:united states|usa|u\.s\.a|north america)\b|\bUS\b|\bU\.S\.")
# "New England" is in the US and "New South Wales" in Australia; "GB" is case-sensitive.
RX_UK_COUNTRY = re.compile(
    r"(?<!new )(?<!south )\b(?i:uk|u\.k\.|united kingdom|great britain|britain|england|scotland|"
    r"wales|northern ireland|gbr)\b|\bGB\b", re.I)
RX_FOREIGN = _rx([
    "ireland", "india", "germany", "deutschland", "france", "netherlands", "belgium", "spain",
    "portugal", "italy", "switzerland", "austria", "poland", "czech republic", "czechia",
    "hungary", "romania", "bulgaria", "serbia", "croatia", "greece", "turkey", "türkiye",
    "sweden", "norway", "denmark", "finland", "estonia", "latvia", "lithuania", "ukraine",
    "israel", "uae", "united arab emirates", "saudi arabia", "qatar", "egypt", "south africa",
    "nigeria", "kenya", "morocco", "singapore", "malaysia", "indonesia", "philippines",
    "vietnam", "thailand", "japan", "china", "hong kong", "taiwan", "korea", "south korea",
    "australia", "new zealand", "brazil", "argentina", "chile", "colombia", "peru",
    "costa rica", "uruguay", "pakistan", "bangladesh", "sri lanka", "luxembourg",
    "south georgia", "south america", "latin america", "emea", "apac", "latam", "europe", "asia",
])
# "mexico" is foreign, but "New Mexico" is a state.
RX_MEXICO = re.compile(r"(?<!new )\bmexico\b", re.I)
RX_CA_PROV = _rx(CA_PROVINCES)
RX_US_STATE = _rx(US_STATES)
RX_CA_CITY = _rx(CA_CITIES)
RX_US_CITY = _rx(US_CITIES)
RX_UK_CITY = _rx(UK_CITIES)
# A part that is just a code, optionally followed by a ZIP or Canadian postal code
# ("WA", "WA 98101", "ON M5V 2T6"), or a part ending in one ("Seattle WA").
RX_CODE = re.compile(r"(?:^|\s)([A-Z]{2,3})(?:\s+(?:\d{5}(?:-\d{4})?|[A-Z]\d[A-Z]\s?\d[A-Z]\d))?$")
# ISO country codes that collide with US state codes ("Berlin, DE", "Bengaluru, IN").
# For these the city in front decides.
AMBIGUOUS_CODES = {"IN", "DE", "CO", "AR", "GA", "PA", "ID", "IL", "MA", "ME", "MN", "MT", "NE",
                   "SC", "AL", "AZ"}
RX_FOREIGN_CITY = _rx([
    "bangalore", "bengaluru", "hyderabad", "pune", "chennai", "mumbai", "gurgaon", "gurugram",
    "noida", "new delhi", "kolkata", "ahmedabad", "berlin", "munich", "münchen", "frankfurt",
    "hamburg", "stuttgart", "cologne", "düsseldorf", "tel aviv", "haifa", "herzliya", "jerusalem",
    "bogota", "bogotá", "medellin", "medellín", "buenos aires", "cordoba", "córdoba", "jakarta",
    "casablanca", "rabat", "valletta", "karnataka", "telangana", "maharashtra", "tamil nadu",
])

# Separators between places. " or "/" and " only in lower case so "Portland, OR" survives.
RX_SUBLOC_SPLIT = re.compile(r"\s*(?:;|\||/|\bor\b|\band\b|&|\n)\s*")
# Separators between the parts of one place ("Toronto, ON", "US-WA-Seattle", "Remote - Canada").
RX_PART_SPLIT = re.compile(r"\s*(?:,|\s-\s|-|–|—|\(|\)|:|·|•)\s*")


def _code(part: str) -> str | None:
    m = RX_CODE.search(part)
    return m.group(1) if m else None


def _country_tier(part: str) -> str | None:
    """Explicit country in one part. Returns 'CA', 'US', 'UK', 'XX' (other country) or None."""
    if RX_CA_COUNTRY.search(part):
        return "CA"
    if RX_US_COUNTRY.search(part):
        return "US"
    if RX_UK_COUNTRY.search(part):
        return "UK"
    if RX_FOREIGN.search(part) or RX_MEXICO.search(part):
        return "XX"
    return None


def _region_tier(parts: list[str], i: int) -> str | None:
    """Province/state name or code in parts[i]. Looks at the part before it for 'CA' and ISO codes."""
    part = parts[i]
    code = _code(part)
    if code == "CA":
        # "CA" is California, except as a country code after a Canadian place:
        # "Toronto, ON, CA" / "Toronto, CA" / "Mississauga, Ontario, CA" -> Canada,
        # but "Ontario, CA" (the city in California) and "San Jose, CA" -> US.
        prev = parts[i - 1] if i > 0 else ""
        if _code(prev) in CA_ABBR or RX_CA_CITY.search(prev):
            return "CA"
        if RX_CA_PROV.fullmatch(prev.strip()) and i >= 2:
            return "CA"
        return "US"
    if code in CA_ABBR:
        return "CA"
    if code in US_ABBR:
        if code in AMBIGUOUS_CODES and i > 0 and RX_FOREIGN_CITY.search(parts[i - 1]):
            return "XX"
        return "US"
    # Full names ("Waterloo, Ontario", "Maui, Hawaii", "Remote in Georgia").
    if RX_CA_PROV.search(part):
        return "CA"
    if RX_US_STATE.search(part):
        return "US"
    return None


def _city_tier(part: str) -> str | None:
    if RX_CA_CITY.search(part):
        return "CA"
    if RX_US_CITY.search(part):
        return "US"
    if RX_UK_CITY.search(part):
        return "UK"
    return None


def _one_location(s: str) -> str | None:
    parts = [p for p in RX_PART_SPLIT.split(s) if p]
    # Countries and states/provinces: the rightmost part that names one decides
    # ("Denmark, WI" -> US, "Irvine, UK" -> foreign, "USA - Vancouver" -> US).
    for i in range(len(parts) - 1, -1, -1):
        c = _country_tier(parts[i]) or _region_tier(parts, i)
        if c:
            return None if c == "XX" else c
    # Only cities left ("Hybrid - Toronto", "NYC").
    for i in range(len(parts) - 1, -1, -1):
        c = _city_tier(parts[i])
        if c:
            return c
    return None


@lru_cache(maxsize=20000)
def location_country(loc: str) -> str | None:
    """Return 'CA', 'US', 'UK' or None for one location string.

    A string naming several places ("Toronto, ON / Seattle, WA") follows job_country's
    priority. Cached: the same strings repeat across postings.
    """
    s = (loc or "").strip()
    if not s:
        return None
    return _pick({_one_location(sub) for sub in RX_SUBLOC_SPLIT.split(s) if sub})


def _pick(found: set) -> str | None:
    # Canada first (no visa needed), then the US, then the UK.
    return next((c for c in ("CA", "US", "UK") if c in found), None)


def job_country(job: Job) -> str | None:
    """Canada wins if any location is Canadian (no sponsorship check needed there)."""
    return _pick({location_country(l) for l in job.locations})


# ================================================================== level

# Internship / co-op wording, including French ("stagiaire") and student programmes.
RX_INTERN = re.compile(
    r"\b(interns?|internships?|externships?|co-?ops?|cooperative education|stagiaires?|"
    r"apprentice(ship)?|working student|werkstudent|summer (analyst|associate|student|fellow(ship)?)|"
    r"(student|undergrad(uate)?)\s+(researcher|research|developer|engineer|"
    r"analyst|scientist|programmer|assistant|worker|trainee)|research student|"
    r"students?(?!\s+(success|services|affairs|loans?|experience|recruit\w*|life|housing))|"
    r"étudiante?|etudiante?|placement student|industrial placement|(summer|off[\s-]cycle)\s+placement|"
    r"pey|undergrad(uate)?)\b", re.I)
# People who RUN intern programmes, not interns: "Internship Program Manager",
# "Co-op Coordinator", "Manager, Internship Programs", "Campus Recruiter".
RX_PROGRAM_STAFF = re.compile(
    r"\b(intern(ship)?s?|co-?ops?|student|campus|university|early[\s-]careers?|new grad)\s+"
    r"(programs?\s+|recruiting\s+|relations\s+|talent\s+)?"
    r"(manager|coordinator|recruiter|director|specialist|partner|advisor|administrator|lead)\b"
    r"|\b(manager|coordinator|recruiter|director|lead),?\s+(of\s+)?(intern(ship)?|co-?op|campus|"
    r"university|student|early[\s-]careers?)\s+(programs?|recruiting|relations|hiring)\b", re.I)
RX_NEWGRAD = re.compile(
    r"\bnew[\s-]?(college[\s-]?)?grad(uate)?s?\b|\bgraduate\b|\bgrad\b|\bncg\b|\buniversity\b|"
    r"\bcampus\b|\bcollege (hire|program)\b|\bearly[\s-]careers?\b|\bearly[\s-]talent\b|\bemerging talent\b|"
    r"\bentry[\s-]?level\b|\bjunior\b|\bjr\b|\brecent grad|\brotation(al)?\s+program\b|\brotational\b|"
    r"\bassociate product manager\b|\bapm\b|\bdevelopment program\b|\banalyst program\b|"
    r"\btrainee\b|\bresidency program\b|\bfuture talent\b|\bclass of 20\d\d\b|\b20\d\d\s+(start|graduate|grad)s?\b|"
    # "Software Engineer I", "Engineer 1", "Developer I" but not "II"/"1st"
    r"\b(engineer|developer|programmer|analyst|scientist|designer|consultant|specialist|"
    r"administrator|sde|swe|associate)\s*,?\s*(i|1)\b(?![iv\d])|\blevel\s*(i|1)\b(?![iv\d])|"
    r"\b(l1|l2|e3|ic1|ic2|sde\s*i|sde\s*1)\b|"
    # "Associate Software Engineer", "Software Engineer Associate"
    r"\bassociate\s+(\w+\s+){0,3}(engineer(ing)?|developer|scientist|programmer|consultant|designer|"
    r"architect)\b|\b(engineer|developer|engineering|programmer)\s+associate\b", re.I)
# Seniority words always disqualify ("Senior Software Engineer, New Grad Mentor").
RX_SENIOR_WORDS = re.compile(
    r"\b(senior|snr|sr\.?|staff|principal|lead|leader|director|head of|vp|vice president|chief|"
    r"distinguished|fellow|manager|mgr|supervisor|expert|postdoc(toral)?|post doctoral)\b", re.I)
# Level 2+ numbering ("Software Engineer II", "Engineer 3") disqualifies unless the title
# explicitly says new grad ("Engineer 2 New Grad - Software", common where L2 is the entry band).
RX_LEVEL_2PLUS = re.compile(
    r"\b(ii|iii|iv|v|2|3|4|5)\s*$|"
    r"\b(engineer|developer|analyst|scientist|designer|consultant|associate|sde|swe)\s*,?\s*"
    r"(ii|iii|iv|2|3|4)\b", re.I)
RX_EXPLICIT_NEWGRAD = re.compile(
    r"\bnew[\s-]?(college[\s-]?)?grad|\buniversity grad|\bearly[\s-]careers?\b|\bentry[\s-]?level\b|"
    r"\bcampus\b", re.I)
# Titles that contain "manager"/"lead" but are entry level.
RX_MANAGER_OK = re.compile(
    r"\b(associate|junior|apm|rotational|intern|graduate|new grad|university|campus|early careers?)\b"
    r".*\b(product|program|project) manager\b|"
    r"\b(product|program|project) manager\b.*\b(intern|new grad|graduate|university|associate|"
    r"early career|campus|rotational)\b|\bmanager\s*(i|1)\b(?![iv\d])", re.I)


def _too_senior(title: str) -> bool:
    if RX_SENIOR_WORDS.search(title) and not RX_MANAGER_OK.search(title):
        return True
    return bool(RX_LEVEL_2PLUS.search(title)) and not RX_EXPLICIT_NEWGRAD.search(title)


def job_level(title: str) -> str | None:
    """Return 'internship', 'newgrad' or None (not entry level)."""
    if RX_PROGRAM_STAFF.search(title):
        return None
    if RX_INTERN.search(title):
        return "internship"
    if RX_NEWGRAD.search(title):
        if _too_senior(title):
            return None
        return "newgrad"
    return None


RX_TERM = re.compile(
    r"\b(summer|fall|autumn|winter|spring)\s*[-/]?\s*(20\d\d)\b|"
    r"\b(20\d\d)\s*[-/]?\s*(summer|fall|autumn|winter|spring)\b|"
    r"\b(january|jan|may|september|sept|sep)\s*[-/]?\s*(20\d\d)\b", re.I)


def job_term(title: str) -> str | None:
    m = RX_TERM.search(title)
    if not m:
        return None
    if m.group(1):
        return f"{m.group(1).title()} {m.group(2)}"
    if m.group(3):
        return f"{m.group(4).title()} {m.group(3)}"
    month = m.group(5).lower()[:3]
    season = {"jan": "Winter", "may": "Summer", "sep": "Fall"}[month]
    return f"{season} {m.group(6)}"


# First month of each term. US "Spring" semesters start in January like Canadian "Winter".
TERM_START_MONTH = {"winter": 1, "spring": 1, "summer": 5, "fall": 9, "autumn": 9}
TERM_GRACE_DAYS = 31     # a term that started under a month ago may still be hiring


def term_started(term: str | None, today: date | None = None) -> bool:
    """True if a term like "Summer 2026" started more than a month ago (too late to apply)."""
    m = re.fullmatch(r"(\w+) (20\d\d)", term or "")
    if not m or m.group(1).lower() not in TERM_START_MONTH:
        return False
    start = date(int(m.group(2)), TERM_START_MONTH[m.group(1).lower()], 1)
    return (today or date.today()) - start > timedelta(days=TERM_GRACE_DAYS)


# ================================================================== not for us
#
# Titles that pass the level and role checks but aren't jobs a Canadian student or new grad
# can take: UK apprenticeships (school-leaver schemes with residency rules), programmes for
# returning interns only, PhD-only and MBA roles, and shift work.
RX_NOT_FOR_US = re.compile(
    r"\bapprentice(ship)?s?\b|\bapprenti\b|"
    r"\breturning\s+interns?\b|\binterns?\s+returning\b|"
    r"\b\d{1,2}\s*(am|pm)\s*[-–]\s*\d{1,2}\s*(am|pm)\b|\b([a-d]|night|day|weekend|evening)\s+shift\b|"
    r"\bph\.?\s?d\b|\bdoctoral\b|\bdoctorate\b|\bmba\b", re.I)
# "PhD" is fine when undergraduates can apply too ("BS/MS/PhD").
RX_UNDERGRAD_OK = re.compile(r"\b(bs|ba|b\.?sc?|bachelor'?s?|undergrad(uate)?)\b", re.I)
# Seniority that only shows in the link: SimplifyJobs shortens "Full Stack Software
# Engineer III" to "Full Stack Software Engineer", but the company's URL keeps "III".
RX_URL_SENIOR = re.compile(
    r"\b(senior|sr|staff|principal)\s+(software|data|full|front|back|machine|engineer|developer|analyst)|"
    r"\b(engineer|developer|analyst|scientist)\s+(ii|iii|iv)\b", re.I)


def not_for_us(job: Job) -> bool:
    """True for apprenticeships, returning-intern-only, PhD-only and shift-work titles,
    and for jobs whose link shows a senior level or "returning interns only"."""
    title = job.title or ""
    m = RX_NOT_FOR_US.search(title)
    if m and not (re.match(r"ph|doct", m.group(0), re.I) and RX_UNDERGRAD_OK.search(title)):
        return True
    url_words = RX_URL_SEP.sub(" ", job.url or "")
    if re.search(r"\breturning\s+interns?\b", url_words, re.I):
        return True
    return bool(RX_URL_SENIOR.search(url_words)) and not RX_EXPLICIT_NEWGRAD.search(title)


# ================================================================== role

# Any of these makes a title relevant, even next to a non-tech word
# ("Marketing Data Analyst" is accepted because it is a data role).
STRONG_TECH = [
    "software", "developer", "développeur", "developpeur", "programmer", "programming", "coding",
    "logiciel", "informatique", "full stack", "full-stack", "fullstack", "frontend", "front end",
    "front-end", "backend", "back end", "back-end", "web", "mobile", "ios", "android",
    "data scientist", "data science", "data engineer", "data engineering", "data analyst",
    "data analytics", "data analysis", "data platform", "big data", "données",
    "machine learning", "ml", "ai", "artificial intelligence", "deep learning", "genai",
    "computer vision", "nlp", "llm", "devops", "mlops", "sre", "site reliability", "cloud",
    "cyber", "cybersecurity", "information security", "application security", "security engineer",
    "security engineering", "security analyst", "network security", "cloud security", "security",
    "it support", "help desk", "helpdesk", "desktop support", "computational", "bioinformatics",
    "firmware", "analog", "rf", "signal integrity", "power integrity", "photonics", "wireless",
    "telecom", "5g", "image analysis", "scripting",
    "embedded", "fpga", "asic", "silicon", "semiconductor", "vlsi", "rtl", "dft", "gpu", "cpu",
    "pcb", "design verification", "verification engineer", "validation", "swe", "sde", "sdet",
    "qa", "quality assurance", "test automation", "test engineer", "forward deployed", "fde",
    "quant", "quantitative", "algorithmic", "robotics", "computer", "computing", "it",
    "information technology", "infrastructure", "network", "networking", "database", "erp",
    "sap", "salesforce", "servicenow", "gis", "server", "analytics", "business intelligence",
    "bi", "ux", "ui", "user experience", "user interface", "user research", "ux research",
    "design research", "design researcher", "product design", "product designer",
    "interaction design", "visual designer", "product manager", "product management",
    "product owner", "product analyst", "product associate", "product strategist",
    "product strategy", "product operations", "product solutions", "offering management", "apm",
    "technical program", "platform engineer", "platform engineering",
    "engineering", "hardware", "electrical", "electronics", "systems", "system", "platform",
    "game", "graphics", "research scientist", "research engineer", "researcher", "robot",
    "research intern", "solutions engineer", "solutions architect", "sales engineer",
    "application development", "applications", "automation", "simulation", "algorithm",
    "algorithms", "blockchain", "technology consultant", "technology analyst",
    "technical consultant", "tech consultant", "it consultant", "technology", "tech",
    "technical", "data", "ingénieur", "ingenieur",
]
# Generic words that only count when they appear next to a tech word (otherwise the
# title falls through to the NON_TECH / SOFT_TECH checks). "Tax Technology Analyst" -> no.
WEAK_TECH = {"tech", "technology", "technical", "data", "systems", "system", "platform",
             "applications", "automation", "validation", "network", "networking", "server",
             "simulation", "electrical", "electronics", "it", "security", "researcher", "robot",
             "engineering"}
# Roles in scope without a tech word: PM/project/program management, BA, consultants, design.
SOFT_TECH = [
    "engineer", "project manager", "project management", "program manager", "program management",
    "project coordinator", "business analyst", "business systems analyst", "systems analyst",
    "consultant", "consulting", "designer", "implementation", "technical support", "analyst",
    "scientist", "architect", "technologist",
]
NON_TECH = [
    "civil", "structural", "geotechnical", "mining", "petroleum", "chemical engineer", "nurse",
    "nursing", "physician", "pharmacist", "pharmacy", "dental", "clinical", "accounting",
    "accountant", "audit", "auditor", "tax", "legal", "lawyer", "paralegal", "counsel",
    "recruiter", "recruiting", "talent acquisition", "human resources", "hr", "payroll",
    "sales", "account executive", "account manager", "business development", "marketing",
    "communications", "public relations", "customer service", "customer success",
    "call centre", "call center", "warehouse", "driver", "retail", "store", "cashier", "teller",
    "branch", "mortgage", "underwriter", "underwriting", "actuarial", "financial advisor",
    "wealth", "investment banking", "equity research", "trader", "trading", "fundraising",
    "event", "events", "social media", "content writer", "copywriter", "journalism", "editorial",
    "trade", "international trade", "compliance", "procurement", "purchasing", "supply chain",
    "logistics", "operations associate", "administrative", "receptionist", "guard",
    "security officer", "technician", "installer", "assembler", "mechanic", "welder",
    "electrician", "operator", "credit", "lending", "insurance", "claims",
    "real estate", "facilities", "construction", "teacher", "tutor", "coach", "counselor",
    "social worker", "veterinary", "therapist", "dietitian", "chef", "cook", "barista",
    "finance", "financial analyst", "investment", "investments", "budget", "credit analyst",
    "graphic designer", "fashion", "interior design", "interior designer", "market research",
    "chemist", "chemistry", "biologist", "biology", "laboratory", "labor", "employment",
    "global markets", "capital markets", "manufacturing",
]
# "Business Developer" is a sales job; without this, "developer" would count as a tech word.
RX_BUSINESS_DEV = re.compile(r"\bbusiness\s+develop\w*", re.I)


class Filters:
    def __init__(self, cfg: dict):
        f = cfg.get("filters", {}) or {}
        self.countries = set(cfg.get("countries", ["CA", "US"]))
        self.rx_strong = _rx(STRONG_TECH + f.get("extra_role_keywords", []))
        self.rx_soft = _rx(SOFT_TECH)
        self.rx_non_tech = _rx(NON_TECH + f.get("extra_exclude_keywords", []))
        extra_ex = f.get("exclude_title_keywords", [])
        self.rx_extra_exclude = _rx(extra_ex) if extra_ex else None

    def role_ok(self, title: str) -> bool:
        if self.rx_extra_exclude and self.rx_extra_exclude.search(title):
            return False
        title = RX_BUSINESS_DEV.sub("business development", title)
        # A specific tech word anywhere wins; generic ones (WEAK_TECH) don't beat a non-tech word.
        strong = [m.lower() for m in self.rx_strong.findall(title)]
        if any(w not in WEAK_TECH for w in strong):
            return True
        if self.rx_non_tech.search(title):
            return False
        return bool(strong or self.rx_soft.search(title))

    def classify(self, job: Job) -> bool:
        """Fill country/category/term. Return True if the job passes location, level and role."""
        job.country = job_country(job)
        if job.country not in self.countries:
            return False
        job.category = job_level(job.title)
        forced = job.extra.get("forced_category")
        if job.category is None and forced:
            # Curated lists (e.g. a new grad list) vouch for the level, unless the title says senior.
            if _too_senior(job.title):
                return False
            job.category = forced
        if job.category is None:
            return False
        if not self.role_ok(job.title) or not_for_us(job):
            return False
        job.term = job_term(job.title) or job.extra.get("term")
        return not term_started(job.term)


# ================================================================== sponsorship (US only)

# Title/URL signals of a cleared or citizens-only role. Community lists have no description,
# so these are the only clue, e.g. an Amazon URL slug ending "...-us-gov-cleared-2027".
RX_CLEARED = re.compile(
    r"\b(cleared|clearance|ts\s*/\s*sci|ts\s+sci|top\s+secret|secret\s+clearance|"
    r"polygraph|u\s*\.?\s*s\s*\.?\s+citizens?(hip)?|us\s+citizens?(hip)?|"
    r"u\s*\.?\s*s\s*\.?\s+persons?|us\s+persons?|citizens?\s+only|gov(ernment)?\s+cleared)\b", re.I)
RX_URL_SEP = re.compile(r"(?:%20|%2[dD]|[-_+/.=?&])+")

# Description phrases saying the employer will not sponsor or needs US citizens / clearance.
RX_NO_SPONSOR = re.compile(
    # "we do not / cannot / will not sponsor ..."
    r"\b(not|unable to|cannot|can't|can not|won't|will not|do not|does not|don't|doesn't|"
    r"are not able to|is not able to|no longer)\s+(be\s+able\s+to\s+)?(currently\s+)?"
    r"(sponsor\b|(provide|offer|support|consider)[^.]{0,60}?(sponsor|visa|h-?1b|work authori[sz]ation))"
    # "... must not now or in the future require sponsorship"
    r"|\b(not|never)\s+(now\s+or\s+in\s+the\s+future\s+|now\s+or\s+in\s+future\s+)?(require|need)"
    r"[^.]{0,50}?sponsorship"
    r"|\bwithout\s+(the\s+)?(need\s+(for|of)\s+|requiring\s+|needing\s+)?(current\s+or\s+future\s+|"
    r"future\s+|any\s+)?(employer\s+|visa\s+|immigration\s+|company\s+)?sponsorship"
    r"|\bno\s+(visa\s+|immigration\s+|h-?1b\s+)?sponsorship"
    r"|\bsponsorship\s+(is\s+|will\s+)?(not|un)\s*(be\s+)?(available|provided|offered)"
    r"|\bnot\s+eligible\s+for\s+(visa\s+|immigration\s+)?sponsorship"
    r"|\b(u\.?s\.?|united states)\s+citizen(ship)?\s+(is\s+)?(required|only)"
    r"|\bmust\s+(be\s+)?(a\s+)?(u\.?s\.?|united states)\s+(citizen|person)"
    r"|\brequires?\s+(u\.?s\.?\s+)?citizenship"
    r"|\b(active|current|ability to obtain|able to obtain|eligib\w+ (for|to obtain))\s+"
    r"[^.]{0,30}security\s+clearance"
    r"|\bsecurity\s+clearance\s+(is\s+)?required"
    r"|\b(ts\s*/\s*sci|top\s+secret)\b"
    r"|\bgreen\s+card\s+holders?\s+only", re.I)
RX_YES_SPONSOR = re.compile(
    r"\b(will|can|able to|happy to|we)\s+(provide\s+|offer\s+)?(visa\s+|h-?1b\s+)?sponsor(ship)?\b"
    r"|\b(visa|immigration|h-?1b)\s+sponsorship\s+(is\s+|may\s+be\s+)?(available|provided|offered)"
    r"|\bsponsorship\s+(is\s+|may\s+be\s+)?available|\bopen\s+to\s+(visa\s+)?sponsorship"
    r"|\boffers?\s+(visa\s+)?sponsorship", re.I)


# UK: Canadians can work there on a Youth Mobility visa without a sponsor, so "no sponsorship"
# and "must have the right to work in the UK" are fine. Only citizenship or clearance rules a job out.
RX_UK_RESTRICTED = re.compile(
    r"\b(british|uk)\s+(citizens?|nationals?)(hip)?\s+(is\s+|are\s+)?(required|only)"
    r"|\bmust\s+(be\s+)?(a\s+)?(british|uk)\s+(citizen|national)"
    r"|\b(sc|dv|security|government)\s+(clearance|cleared|vetting)\b"
    r"|\bclearance\s+(is\s+)?required\b", re.I)


def uk_restricted(job: Job) -> bool:
    """True if a UK posting needs citizenship or a security clearance."""
    url_words = RX_URL_SEP.sub(" ", job.url or "")
    return bool(RX_CLEARED.search(job.title or "") or RX_CLEARED.search(url_words)
                or RX_UK_RESTRICTED.search(job.description or ""))


def sponsorship_status(job: Job) -> str:
    """'yes', 'no' or 'unknown'.

    Order: a clearance/citizenship signal in the title or URL always means 'no'; then a value
    the source provides; then the description text.
    """
    url_words = RX_URL_SEP.sub(" ", job.url or "")
    if RX_CLEARED.search(job.title or "") or RX_CLEARED.search(url_words):
        return "no"
    if job.sponsorship in ("yes", "no"):
        return job.sponsorship
    text = job.description or ""
    if RX_NO_SPONSOR.search(text):
        return "no"
    if RX_YES_SPONSOR.search(text):
        return "yes"
    return "unknown"
