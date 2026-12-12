"""Workday career sites (banks, telecoms, insurers, many large employers).

Search: POST https://{tenant}.{host}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs
        body {"appliedFacets": {}, "limit": 20, "offset": N, "searchText": "..."}
Detail: GET  https://{tenant}.{host}.myworkdayjobs.com/wday/cxs/{tenant}/{site}{externalPath}

Quirks:
  * limit above 20 returns HTTP 400.
  * "total" is only filled on the first page; later pages report total=0.
  * The list gives "N Locations" instead of names for multi-location jobs, and a relative
    "Posted 3 Days Ago" date; enrich() fetches the detail for real locations and date.
  * Search is fuzzy (searchText "intern" also matches "Internal Audit"), so filtering
    still happens downstream. Each query costs 1-3 requests.

Config entry: {"name": "RBC", "platform": "workday", "tenant": "rbc", "host": "wd3", "site": "RBCGLOBAL1"}
Optional "queries": [...] to override QUERIES.
"""

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone

from ..filters import job_level
from ..models import FetchError, Job, RateLimited, get_json, html_to_text, parse_time

NAME = "workday"
# Kept short on purpose: Workday rate-limits by IP across all companies.
QUERIES = ["intern", "co-op", "new grad", "graduate", "student"]
PAGE = 20          # Workday's maximum page size
MAX_PAGES = 10     # safety cap per query
# Workday throttles cloud servers (like the Oracle VM) much harder than home connections and
# answers bursts with HTTP 429. Companies on one cluster are checked one at a time, so this
# pause spreads a cluster's searches over the hour instead of firing them back to back:
# the busiest cluster (wd3, ~28 companies x 5 searches) takes about 20 minutes per cycle.
PAUSE = 8.0
# After a 429 or a maintenance page, leave the whole cluster alone for longer than one check
# interval (60 min), so the next cycle skips it instead of hitting it again straight away.
COOLDOWN = 65 * 60

# Server cluster (wd1, wd3, ...) -> time.monotonic() until which we don't contact it.
_cooldown_until: dict[str, float] = {}

# Results are ordered by relevance, so we keep reading pages only while they still contain
# intern / new grad titles. Small companies stop after one page; big ones (e.g. NVIDIA,
# with 100+ internships) go as deep as needed.


def _base(entry):
    return f"https://{entry['tenant']}.{entry['host']}.myworkdayjobs.com"


def _api(entry):
    return f"{_base(entry)}/wday/cxs/{entry['tenant']}/{entry['site']}"


def _posted(text: str | None):
    """Turn "Posted Today" / "Posted Yesterday" / "Posted 30+ Days Ago" into an approximate datetime."""
    if not text:
        return None
    now = datetime.now(timezone.utc)
    t = text.lower()
    if "today" in t:
        return now
    if "yesterday" in t:
        return now - timedelta(days=1)
    m = re.search(r"(\d+)\+?\s+days?", t)
    return now - timedelta(days=int(m.group(1))) if m else None


def rate_group(entry) -> str:
    """Companies on the same Workday server cluster (wd1, wd3, ...) share a rate limit."""
    return entry["host"]


def _job_id(p: dict, path: str) -> str:
    # bulletFields[0] is the requisition id on the tenants we checked ("R_1526550", "JR2027176");
    # the externalPath ends with "_<req id>" as a fallback.
    bullets = p.get("bulletFields") or []
    return bullets[0] if bullets else path.rsplit("_", 1)[-1]


async def fetch(session, entry):
    url = f"{_api(entry)}/jobs"
    host = entry["host"]
    if time.monotonic() < _cooldown_until.get(host, 0):
        raise RateLimited(f"{host} is cooling down after a rate limit")
    found: dict[str, Job] = {}
    error = None
    for q in entry.get("queries", QUERIES):
        if error:
            break   # once a request fails (usually rate limiting), more requests only make it worse
        total = None
        for page in range(MAX_PAGES):
            body = {"appliedFacets": {}, "limit": PAGE, "offset": page * PAGE, "searchText": q}
            try:
                # No quick retries: a retry seconds after a 429 only deepens the block.
                data = await get_json(session, url, method="POST", json=body, retries=0,
                                      headers={"Content-Type": "application/json"})
            except FetchError as e:
                error = e
                break
            await asyncio.sleep(PAUSE)
            if total is None:
                total = data.get("total") or 0   # only valid on the first page
            posts = data.get("jobPostings") or []
            entry_level_on_page = sum(1 for p in posts if job_level(p.get("title") or ""))
            for p in posts:
                path = p.get("externalPath", "")
                if not path:
                    continue
                job_id = _job_id(p, path)
                if job_id in found:
                    continue
                loc = (p.get("locationsText") or "").strip()
                multi = bool(re.match(r"^\d+\s+locations?$", loc, re.I))
                found[job_id] = Job(
                    source=NAME, company=entry["name"], job_id=job_id, title=(p.get("title") or "").strip(),
                    url=f"{_base(entry)}/en-US/{entry['site']}{path}",
                    locations=[] if multi or not loc else [loc], posted_at=_posted(p.get("postedOn")),
                    remote="remote" in (loc + " " + (p.get("remoteType") or "")).lower(),
                    extra={"path": path, "needs_detail": multi},
                )
            if len(posts) < PAGE or (page + 1) * PAGE >= total or entry_level_on_page == 0:
                break
    if isinstance(error, RateLimited):
        # Workday limits by IP across a whole cluster, so pause every company on it.
        _cooldown_until[host] = time.monotonic() + COOLDOWN
        if not found:
            raise error
    elif error and not found:
        raise FetchError(f"Workday search failed for {entry['name']}: {error}")
    return list(found.values())


async def enrich(session, entry, job):
    """Fetch the posting detail: full location list (with country), exact date, description."""
    data = await get_json(session, f"{_api(entry)}{job.extra['path']}")
    info = data.get("jobPostingInfo") or {}
    locs = [l for l in [info.get("location")] + list(info.get("additionalLocations") or []) if l]
    # Only the primary location has a structured country; add it when the text lacks it.
    country = (info.get("country") or {}).get("descriptor", "")
    if country and locs and country.lower() not in locs[0].lower():
        locs[0] = f"{locs[0]}, {country}"
    if locs:
        job.locations = locs
    # startDate ("2026-10-30") is the real posting date; the list only had "N Days Ago".
    job.posted_at = parse_time(info.get("startDate")) or job.posted_at
    if "remote" in (info.get("remoteType") or "").lower():
        job.remote = True
    job.description = html_to_text(info.get("jobDescription"))
    job.extra["needs_detail"] = False
