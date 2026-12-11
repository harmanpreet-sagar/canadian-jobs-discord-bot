"""Microsoft careers fetcher (Eightfold "PCSX" site at apply.careers.microsoft.com).

Endpoints (public JSON used by the careers site itself, no auth):
  GET /api/pcsx/search?domain=microsoft.com&query=..&location=..&start=N
      -> data.positions (10 per page, fixed), data.count = total hits
  GET /api/pcsx/position_details?position_id=..&domain=microsoft.com&hl=en
      -> data.jobDescription (HTML)

Quirks:
  * Aggressive rate limiting: bursts of more than ~2-3 requests get
    HTTP 429 "Please try again later". We pace requests (REQUEST_DELAY) and
    let get_json back off on 429.
  * Keyword search is fuzzy ("new grad" matches anything with "new"), so
    noisy queries get a smaller page cap; results are relevance-ordered.
  * The `seniority` filter shown in the UI is ignored by the API.
"""

from __future__ import annotations

import asyncio

import aiohttp

from ..models import FetchError, Job, get_json, html_to_text, log, parse_time

NAME = "microsoft"

BASE = "https://apply.careers.microsoft.com"
SEARCH_URL = BASE + "/api/pcsx/search"
DETAILS_URL = BASE + "/api/pcsx/position_details"
DOMAIN = "microsoft.com"
PAGE_SIZE = 10            # fixed by the API
REQUEST_DELAY = 6.0       # seconds between requests to stay under the rate limit
RETRIES = 4               # get_json backoff: 2+4+8+16 s on 429

LOCATIONS = ["United States", "Canada", "United Kingdom"]
# query -> max pages. "intern" is precise and can have many hits; the others
# are fuzzy, so only their top (most relevant) pages are worth reading.
QUERIES = {"intern": 10, "co-op": 3, "new grad": 3, "university": 3, "early career": 3}

COUNTRY_NAMES = {"US": "USA", "CA": "Canada", "GB": "UK"}

_lock = asyncio.Lock()   # serialise requests across concurrent callers


async def _get(session: aiohttp.ClientSession, url: str, params: dict) -> dict:
    async with _lock:
        try:
            return await get_json(session, url, params=params, retries=RETRIES)
        finally:
            await asyncio.sleep(REQUEST_DELAY)


def _fmt_location(loc: str) -> str:
    # standardizedLocations look like "Redmond, WA, US" or just "US".
    parts = [p.strip() for p in loc.split(",")]
    if parts and parts[-1] in COUNTRY_NAMES:
        parts[-1] = COUNTRY_NAMES[parts[-1]]
    return ", ".join(parts)


def _to_job(raw: dict, company: str) -> Job:
    locs = raw.get("standardizedLocations") or raw.get("locations") or []
    return Job(
        source=NAME,
        company=company,
        job_id=str(raw["id"]),
        title=(raw.get("name") or "").strip(),
        url=f"{BASE}/careers/job/{raw['id']}",
        locations=[_fmt_location(l) for l in locs],
        posted_at=parse_time(raw.get("postedTs") or raw.get("creationTs")),
        description=None,   # not in search results; see fetch_description()
        remote=(raw.get("workLocationOption") or "").lower() == "remote",
        extra={"display_job_id": raw.get("displayJobId"), "department": raw.get("department")},
    )


async def fetch(session: aiohttp.ClientSession, entry: dict) -> list[Job]:
    company = entry.get("name", "Microsoft")
    seen: dict[str, Job] = {}
    for query, max_pages in QUERIES.items():
        for location in LOCATIONS:
            for page in range(max_pages):
                params = {"domain": DOMAIN, "query": query, "location": location,
                          "start": page * PAGE_SIZE}
                try:
                    data = (await _get(session, SEARCH_URL, params)).get("data") or {}
                except FetchError as e:
                    log.warning("microsoft: %r in %s page %d failed: %s", query, location, page, e)
                    break
                positions = data.get("positions") or []
                for raw in positions:
                    job = _to_job(raw, company)
                    seen.setdefault(job.job_id, job)
                if len(positions) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= data.get("count", 0):
                    break
    return list(seen.values())


async def fetch_description(session: aiohttp.ClientSession, entry: dict, job: Job) -> str:
    params = {"position_id": job.job_id, "domain": DOMAIN, "hl": "en"}
    data = (await _get(session, DETAILS_URL, params)).get("data") or {}
    return html_to_text(data.get("jobDescription"))
