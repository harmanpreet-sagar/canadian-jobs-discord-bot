"""Google careers fetcher (google.com/about/careers/applications).

There is no separate public JSON API: the results page
  GET https://www.google.com/about/careers/applications/jobs/results?...
is server-rendered and embeds the search results as JSON in an
`AF_initDataCallback({key: 'ds:1', ..., data: [...]})` script block. We fetch
the HTML and parse that block. No cookies or tokens are needed.

Useful params (repeatable): location=Canada, location=United States,
target_level=INTERN_AND_APPRENTICE | EARLY, q=<keywords>, page=N (20 per page).

ds:1 data layout: [jobs, None, total_count, page_size]; each job is a
positional list (indexes documented in _to_job). Descriptions are included,
so no fetch_description() is needed. Being positional, this layout could
change without notice — if parsing fails we log and return nothing.
"""

from __future__ import annotations

import json
import re

import aiohttp

from ..models import USER_AGENT, FetchError, Job, RateLimited, html_to_text, log, parse_time

NAME = "google"

RESULTS_URL = "https://www.google.com/about/careers/applications/jobs/results"
JOB_URL = RESULTS_URL + "/{id}-{slug}"
PAGE_SIZE = 20
MAX_PAGES = 10
LOCATIONS = ["Canada", "United States", "United Kingdom"]

# Level filters are the most precise; keyword searches catch postings whose
# level is tagged differently (e.g. "MID" new-grad PhD roles).
SEARCHES = [
    [("target_level", "INTERN_AND_APPRENTICE")],
    [("target_level", "EARLY")],
    [("q", "intern")],
    [("q", "new grad")],
    [("q", "university graduate")],
    [("q", "student")],
]

_DS1_RE = re.compile(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel", re.S)


async def _get_page(session: aiohttp.ClientSession, params: list[tuple[str, str]]) -> list:
    try:
        async with session.get(RESULTS_URL, params=params, headers={"User-Agent": USER_AGENT},
                               timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 429:   # asked to slow down: retry next cycle, not a failure
                raise RateLimited(f"HTTP 429 from {RESULTS_URL}")
            if r.status != 200:
                raise FetchError(f"HTTP {r.status} from {RESULTS_URL}")
            text = await r.text()
    except aiohttp.ClientError as e:
        raise FetchError(f"{type(e).__name__} from {RESULTS_URL}") from e
    m = _DS1_RE.search(text)
    if not m:
        raise FetchError("google: ds:1 data block not found (page layout changed?)")
    return json.loads(m.group(1))


def _rich(field) -> str:
    # Text fields are stored as [None, "<html>"].
    if isinstance(field, list) and len(field) > 1 and isinstance(field[1], str):
        return field[1]
    return ""


def _ts(field):
    # Timestamps are [seconds, nanos].
    return parse_time(field[0]) if isinstance(field, list) and field else None


def _to_job(raw: list, company_default: str) -> Job:
    # Indexes: 0 id, 1 title, 3 responsibilities, 4 qualifications, 7 company
    # (Google/YouTube/DeepMind...), 9 locations, 10 about, 12 created, 13 published.
    job_id, title = str(raw[0]), raw[1]
    locations = [loc[0] for loc in (raw[9] or []) if loc and loc[0]]
    description = html_to_text(" ".join([_rich(raw[10]), _rich(raw[3]), _rich(raw[4])]))
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return Job(
        source=NAME,
        company=company_default,
        job_id=job_id,
        title=title,
        url=JOB_URL.format(id=job_id, slug=slug),
        locations=locations,
        posted_at=_ts(raw[13]) or _ts(raw[12]),
        description=description or None,
        remote=any("remote" in l.lower() for l in locations),
        extra={"brand": raw[7] if len(raw) > 7 else None},
    )


async def fetch(session: aiohttp.ClientSession, entry: dict) -> list[Job]:
    company = entry.get("name", "Google")
    seen: dict[str, Job] = {}
    for search in SEARCHES:
        for page in range(1, MAX_PAGES + 1):
            params = [("location", loc) for loc in LOCATIONS] + search + [("page", str(page))]
            try:
                data = await _get_page(session, params)
                jobs, total = data[0] or [], data[2] or 0
                for raw in jobs:
                    job = _to_job(raw, company)
                    seen.setdefault(job.job_id, job)
            except (FetchError, ValueError, IndexError, TypeError) as e:
                log.warning("google: search %s page %d failed: %s", search, page, e)
                break
            if len(jobs) < PAGE_SIZE or page * PAGE_SIZE >= total:
                break
    return list(seen.values())
