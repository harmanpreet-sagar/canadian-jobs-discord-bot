"""Community job lists on GitHub (SimplifyJobs format: .github/scripts/listings.json).

Also reads vanshb03's lists, which use the same format but link through go.vansh.nyc short
links; those jobs are marked so the bot looks up the real address before checking them.

Config entry: {"name": "SimplifyJobs New Grad", "platform": "github", "category": "newgrad",
               "url": "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"}
"""

import asyncio

import aiohttp

from ..models import USER_AGENT, FetchError, Job, RateLimited, parse_time

NAME = "github"
SHORT_LINK_HOSTS = ("go.vansh.nyc",)
SPONSOR = {"Offers Sponsorship": "yes", "Does Not Offer Sponsorship": "no", "U.S. Citizenship is Required": "no"}

_cache: dict[str, tuple[str, list[Job]]] = {}   # url -> (etag, jobs)


async def fetch(session, entry):
    url = entry["url"]
    headers = {"User-Agent": USER_AGENT}
    cached = _cache.get(url)
    if cached:
        headers["If-None-Match"] = cached[0]
    try:
        # The files are ~12 MB, so allow a generous download time.
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=300)) as r:
            if r.status == 304 and cached:
                return cached[1]
            if r.status == 429:   # asked to slow down: retry next cycle, not a failure
                raise RateLimited(f"HTTP 429 from {url}")
            if r.status != 200:
                raise FetchError(f"HTTP {r.status} from {url}")
            data = await r.json(content_type=None)
            etag = r.headers.get("ETag", "")
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise FetchError(f"{type(e).__name__} from {url}") from e

    jobs = []
    for j in data:
        if not j.get("active") or not j.get("is_visible", True):
            continue
        terms = [t for t in j.get("terms", []) or [] if t and t != "N/A"]
        jobs.append(Job(
            source=NAME, company=j.get("company_name", "?"), job_id=str(j["id"]), title=j.get("title", ""),
            url=j.get("url", ""), locations=j.get("locations") or [],
            posted_at=parse_time(j.get("date_posted")), sponsorship=SPONSOR.get(j.get("sponsorship")),
            extra={"forced_category": entry.get("category"), "term": terms[0] if terms else None,
                   "via": entry.get("via"),
                   "short_url": any(h in (j.get("url") or "") for h in SHORT_LINK_HOSTS)},
        ))
    _cache[url] = (etag, jobs)
    return jobs
