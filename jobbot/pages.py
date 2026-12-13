"""Read a job's own page when the source gave no description.

Community lists (SimplifyJobs) only give a title, a link and sometimes a sponsorship flag,
and the flag often arrives hours after the job does. Before posting a US or UK job from
such a list, the bot reads the posting itself and checks it for citizenship, clearance or
no-sponsorship wording.

Workday and Greenhouse pages are built by JavaScript, so their JSON APIs are used instead.
Everything else is fetched as HTML and reduced to text; a page that can't be read gives None.
"""

from __future__ import annotations

import asyncio
import re

import aiohttp

from .models import USER_AGENT, FetchError, get_json, html_to_text

MAX_BYTES = 2_000_000     # enough for any job page; stops runaway downloads

# https://{tenant}.wd5.myworkdayjobs.com/[en-US/]{site}/job/{location}/{title}_{id}
RX_WORKDAY = re.compile(
    r"https?://(?P<host>(?P<tenant>[\w-]+)\.wd\d+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?"
    r"(?P<site>[\w-]+)(?P<path>/job/[^?#]+)")
# boards.greenhouse.io/{board}/jobs/{id} or job-boards.greenhouse.io/{board}/jobs/{id}
RX_GREENHOUSE = re.compile(r"greenhouse\.io/(?:embed/job_app\?for=)?(?P<board>[\w-]+)/jobs/(?P<id>\d+)")


async def resolve_url(session: aiohttp.ClientSession, url: str) -> str:
    """Follow a short link (go.vansh.nyc/1YU) to the real job page without downloading it.
    Returns the original link if it can't be resolved."""
    try:
        async with session.head(url, allow_redirects=False, headers={"User-Agent": USER_AGENT},
                                timeout=aiohttp.ClientTimeout(total=15)) as r:
            location = r.headers.get("Location", "")
            return location if r.status in (301, 302, 303, 307, 308) and location.startswith("http") else url
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return url


async def fetch_page_text(session: aiohttp.ClientSession, url: str) -> str | None:
    """Plain text of the job description at `url`, or None if it can't be read."""
    try:
        if m := RX_WORKDAY.match(url or ""):
            api = f"https://{m['host']}/wday/cxs/{m['tenant']}/{m['site']}{m['path']}"
            data = await get_json(session, api, retries=0)
            return html_to_text((data.get("jobPostingInfo") or {}).get("jobDescription"))
        if m := RX_GREENHOUSE.search(url or ""):
            api = f"https://boards-api.greenhouse.io/v1/boards/{m['board']}/jobs/{m['id']}"
            data = await get_json(session, api, retries=0)
            return html_to_text(data.get("content"))
        return await _html_text(session, url)
    except (FetchError, aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None


async def _html_text(session: aiohttp.ClientSession, url: str) -> str | None:
    if not url.startswith("http"):
        return None
    async with session.get(url, headers={"User-Agent": USER_AGENT},
                           timeout=aiohttp.ClientTimeout(total=20)) as r:
        if r.status != 200 or "html" not in r.headers.get("Content-Type", "html"):
            return None
        raw = await r.content.read(MAX_BYTES)
    html = raw.decode("utf-8", errors="replace")
    # Scripts and styles are code, not text, but some sites (Ashby, Lever) keep the
    # description as JSON inside a script, so only styles are dropped.
    html = re.sub(r"<style\b.*?</style>", " ", html, flags=re.S | re.I)
    return html_to_text(html) or None
