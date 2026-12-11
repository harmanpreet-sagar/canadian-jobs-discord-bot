"""Netflix careers fetcher (Eightfold site at explore.jobs.netflix.net).

Endpoints (public JSON behind the careers site, no auth):
  GET /api/apply/v2/jobs?domain=netflix.com&query=..&location=..&start=N&num=10
      -> positions (max 10 per page regardless of `num`), count = total hits
  GET /api/apply/v2/jobs/<id>?domain=netflix.com
      -> same fields plus job_description (HTML)

Note: unlike Microsoft's Eightfold tenant, the newer /api/pcsx/* endpoints
are disabled here ("PCSX is not enabled"), so we use the classic v2 API.
"""

from __future__ import annotations

import aiohttp

from ..models import FetchError, Job, get_json, html_to_text, log, parse_time

NAME = "netflix"

BASE = "https://explore.jobs.netflix.net"
SEARCH_URL = BASE + "/api/apply/v2/jobs"
DOMAIN = "netflix.com"
PAGE_SIZE = 10      # server-side cap
MAX_PAGES = 10
LOCATIONS = ["United States", "Canada", "United Kingdom"]
QUERIES = ["intern", "internship", "co-op", "new grad", "university", "graduate", "early career"]

COUNTRY_NAMES = {"United States of America": "USA"}


def _fmt_location(loc: str) -> str:
    # "Los Gatos,California,United States of America" -> "Los Gatos, California, USA"
    parts = [p.strip() for p in loc.split(",") if p.strip()]
    if parts:
        parts[-1] = COUNTRY_NAMES.get(parts[-1], parts[-1])
    return ", ".join(parts)


def _to_job(raw: dict, company: str) -> Job:
    locs = raw.get("locations") or ([raw["location"]] if raw.get("location") else [])
    return Job(
        source=NAME,
        company=company,
        job_id=str(raw["id"]),
        title=(raw.get("name") or "").strip(),
        url=raw.get("canonicalPositionUrl") or f"{BASE}/careers/job/{raw['id']}",
        locations=[_fmt_location(l) for l in locs],
        posted_at=parse_time(raw.get("t_create")),
        description=html_to_text(raw.get("job_description")) or None,  # empty in search results
        remote=(raw.get("work_location_option") or "").lower() == "remote",
        extra={"ats_job_id": raw.get("ats_job_id"), "department": raw.get("department")},
    )


async def fetch(session: aiohttp.ClientSession, entry: dict) -> list[Job]:
    company = entry.get("name", "Netflix")
    seen: dict[str, Job] = {}
    for query in QUERIES:
        for location in LOCATIONS:
            for page in range(MAX_PAGES):
                params = {"domain": DOMAIN, "query": query, "location": location,
                          "start": page * PAGE_SIZE, "num": PAGE_SIZE}
                try:
                    data = await get_json(session, SEARCH_URL, params=params)
                except FetchError as e:
                    log.warning("netflix: %r in %s failed: %s", query, location, e)
                    break
                positions = data.get("positions") or []
                for raw in positions:
                    job = _to_job(raw, company)
                    seen.setdefault(job.job_id, job)
                if len(positions) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= data.get("count", 0):
                    break
    return list(seen.values())


async def fetch_description(session: aiohttp.ClientSession, entry: dict, job: Job) -> str:
    data = await get_json(session, f"{SEARCH_URL}/{job.job_id}", params={"domain": DOMAIN})
    return html_to_text(data.get("job_description"))
