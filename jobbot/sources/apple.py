"""Apple careers fetcher (jobs.apple.com).

The site is a server-rendered React Router app: both the search page
  GET https://jobs.apple.com/en-us/search?search=..&location=..&team=..&page=N
and the job page
  GET https://jobs.apple.com/en-us/details/<id>/<slug>
embed their data as `window.__staticRouterHydrationData = JSON.parse("...")`.
We parse that instead of calling the internal /api/role/search endpoint,
which requires a CSRF token. No cookies or tokens are needed this way.

Quirks:
  * 20 results per page; `page` is 1-based.
  * Keyword search is very fuzzy ("intern" matches "internal", "new grad"
    matches ~3000 jobs), so we rely mainly on the Students > Internships team
    filter and only use narrower keywords.
  * A posting open in several cities is returned once per city with the same
    id; we merge those into one Job with several locations.
  * Search results only carry a short summary, so fetch_description() reads
    the job page for the full text.
"""

from __future__ import annotations

import json
import re

import aiohttp

from ..models import USER_AGENT, FetchError, Job, RateLimited, html_to_text, log, parse_time

NAME = "apple"

BASE = "https://jobs.apple.com/en-us"
PAGE_SIZE = 20
MAX_PAGES = 10
LOCATIONS = ["united-states-USA", "canada-CANC", "united-kingdom-GBR"]
INTERN_TEAM = "internships-STDNT-INTRN"
KEYWORDS = ["internship", "graduate", "co-op", "university", "student"]

COUNTRY_NAMES = {"United States of America": "USA"}

_HYDRATION_RE = re.compile(r'window\.__staticRouterHydrationData = JSON\.parse\((".*?")\);', re.S)


async def _loader_data(session: aiohttp.ClientSession, url: str, params=None) -> dict:
    """Fetch an Apple jobs page and return its React Router loaderData."""
    try:
        async with session.get(url, params=params, headers={"User-Agent": USER_AGENT},
                               timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 429:   # asked to slow down: retry next cycle, not a failure
                raise RateLimited(f"HTTP 429 from {url}")
            if r.status != 200:
                raise FetchError(f"HTTP {r.status} from {url}")
            text = await r.text()
    except aiohttp.ClientError as e:
        raise FetchError(f"{type(e).__name__} from {url}") from e
    m = _HYDRATION_RE.search(text)
    if not m:
        raise FetchError(f"apple: hydration data not found in {url}")
    # The payload is a JS string literal holding JSON, hence the double decode.
    return json.loads(json.loads(m.group(1)))["loaderData"]


def _fmt_location(loc: dict) -> str:
    country = loc.get("countryName") or ""
    parts = [loc.get("name"), loc.get("stateProvince"), COUNTRY_NAMES.get(country, country)]
    return ", ".join(p for p in parts if p)


def _to_job(raw: dict, company: str) -> Job:
    job_id = raw.get("id") or raw.get("reqId")
    return Job(
        source=NAME,
        company=company,
        job_id=job_id,
        title=(raw.get("postingTitle") or "").strip(),
        url=f"{BASE}/details/{job_id}/{raw.get('transformedPostingTitle') or ''}",
        locations=[_fmt_location(l) for l in raw.get("locations") or []],
        posted_at=parse_time(raw.get("postDateInGMT")),
        description=None,   # only a summary in search results; see fetch_description()
        remote=bool(raw.get("homeOffice")),
        extra={"summary": raw.get("jobSummary"),
               "team": (raw.get("team") or {}).get("teamName"),
               "slug": raw.get("transformedPostingTitle")},
    )


async def _search(session, params: dict) -> list[dict]:
    results = []
    for page in range(1, MAX_PAGES + 1):
        data = (await _loader_data(session, f"{BASE}/search", {**params, "page": page}))["search"]
        batch = data.get("searchResults") or []
        results.extend(batch)
        if len(batch) < PAGE_SIZE or page * PAGE_SIZE >= (data.get("totalRecords") or 0):
            break
    return results


async def fetch(session: aiohttp.ClientSession, entry: dict) -> list[Job]:
    company = entry.get("name", "Apple")
    searches = [{"team": INTERN_TEAM, "location": loc} for loc in LOCATIONS]
    searches += [{"search": kw, "location": loc} for kw in KEYWORDS for loc in LOCATIONS]

    seen: dict[str, Job] = {}
    for params in searches:
        try:
            raws = await _search(session, params)
        except (FetchError, ValueError, KeyError) as e:
            log.warning("apple: search %s failed: %s", params, e)
            continue
        for raw in raws:
            job = _to_job(raw, company)
            if job.job_id in seen:
                # Same posting listed for another city: merge locations.
                known = seen[job.job_id]
                known.locations += [l for l in job.locations if l not in known.locations]
            else:
                seen[job.job_id] = job
    return list(seen.values())


async def fetch_description(session: aiohttp.ClientSession, entry: dict, job: Job) -> str:
    url = f"{BASE}/details/{job.job_id}/{job.extra.get('slug') or ''}"
    data = (await _loader_data(session, url))["jobDetails"]["jobsData"]
    parts = [data.get("jobSummary"), data.get("description"),
             "Minimum qualifications: " + data["minimumQualifications"] if data.get("minimumQualifications") else None,
             "Preferred qualifications: " + data["preferredQualifications"] if data.get("preferredQualifications") else None]
    return html_to_text("\n".join(p for p in parts if p))
