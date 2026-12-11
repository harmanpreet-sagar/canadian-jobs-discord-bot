"""iCIMS career sites (used by many Canadian banks, insurers and asset managers).

iCIMS has no public JSON API, so we read the same public HTML pages a visitor sees:
  Search: GET https://{host}/jobs/search?ss=1&searchKeyword=<q>&pr=<page>&in_iframe=1
  Job:    GET https://{host}/jobs/{id}/job?in_iframe=1
`in_iframe=1` returns the bare listing without the company's site wrapper. Both paths are
allowed by the sites' robots.txt.

Search results list the title, location ("CA-ON-Greater Toronto Area" = country-region-city)
and posted date. Job pages embed a schema.org JobPosting (JSON-LD) with the full
description, exact date and structured locations, which enrich() reads.

Config entry: {"name": "Mackenzie Investments", "platform": "icims",
               "host": "careersen-mackenzieinvestments.icims.com"}
Optional "queries": [...] to override QUERIES.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
from datetime import datetime, timezone

import aiohttp

from ..filters import job_level
from ..models import USER_AGENT, FetchError, Job, RateLimited, html_to_text, parse_time

NAME = "icims"
QUERIES = ["intern", "co-op", "new grad", "graduate", "student"]
MAX_PAGES = 5      # safety cap per query
PAUSE = 0.5        # seconds between requests to the same site

COUNTRIES = {"CA": "Canada", "US": "USA", "GB": "UK", "UK": "UK"}

# Pieces of the search results page.
_CARD_SPLIT = re.compile(r'<li[^>]*class="[^"]*iCIMS_JobCardItem')
_JOB_LINK = re.compile(r'href="(https?://[^"]+?/jobs/(\d+)/[^"]*?)"', re.I)
_TITLE_ATTR = re.compile(r'title="\d+\s*-\s*([^"]+)"')
_H3 = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)
# Cards show fields as label/value pairs, either in the header
#   <span class="sr-only field-label">Job Locations</span> <span>CA-ON-Toronto</span>
# or in an "additional fields" list
#   <dt class="iCIMS_JobHeaderField">... Location ...</dt> <dd ...><span>CA-ON-Toronto</span>
_HEADER_FIELD = re.compile(r'field-label">([^<]+)</span>\s*(</?(?:span|dt)[^>]*>.*?)</(?:span|dd)>', re.S)
_LIST_FIELD = re.compile(r"<dt[^>]*iCIMS_JobHeaderField[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", re.S)
LOCATION_LABELS = {"job locations", "job location", "locations", "location", "city"}
_POSTED = re.compile(r"(\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2} [AP]M)")
_PAGES = re.compile(r"of\s+(\d+)\s*,\s*Current Page", re.I)
_LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def rate_group(entry) -> str:
    """All iCIMS sites run on shared infrastructure, so they share one concurrency limit."""
    return "icims"


def normalize_location(raw: str) -> str:
    """Turn iCIMS codes into readable text: "CA-ON-Toronto" -> "Toronto, ON, Canada"."""
    raw = html.unescape(re.sub(r"<[^>]+>", " ", raw)).strip()
    m = re.match(r"^([A-Z]{2})-([A-Z]{2})-(.+)$", raw)
    if m:
        country, region, city = m.groups()
        return f"{city.strip()}, {region}, {COUNTRIES.get(country, country)}"
    m = re.match(r"^([A-Z]{2})-(.+)$", raw)          # "CA-Remote" / "US-Remote"
    if m:
        country, rest = m.groups()
        return f"{rest.strip()}, {COUNTRIES.get(country, country)}"
    return raw


def _split_locations(raw: str) -> list[str]:
    """A card can list several locations, separated by "|" or by commas between codes."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw)).strip()
    if not text or re.match(r"^(multiple|various)\b", text, re.I):
        return []
    parts = re.split(r"\s*\|\s*|,\s*(?=[A-Z]{2}-)", text)
    return [normalize_location(p) for p in parts if p.strip()]


def _posted(text: str | None) -> datetime | None:
    # Shown in the site's local time without a zone; close enough for "posted" display.
    try:
        return datetime.strptime(text, "%m/%d/%Y %I:%M %p").replace(tzinfo=timezone.utc) if text else None
    except ValueError:
        return None


def _card_fields(chunk: str) -> dict[str, str]:
    """Collect a card's label -> value pairs (labels lower-cased)."""
    fields = {}
    for label, value in _LIST_FIELD.findall(chunk) + _HEADER_FIELD.findall(chunk):
        label = html_to_text(label).strip().lower()
        if label and label not in fields:
            fields[label] = value
    return fields


def parse_search_page(page: str, host: str, company: str) -> tuple[list[Job], int]:
    """Return (jobs on this page, total page count)."""
    jobs: dict[str, Job] = {}
    chunks = _CARD_SPLIT.split(page)[1:]
    if not chunks:
        # Other templates: no cards, so fall back to every job link on the page.
        chunks = [m.group(0) for m in re.finditer(r"<a[^>]+/jobs/\d+/[^>]*>.*?</a>", page, re.S)]
    for chunk in chunks:
        link = _JOB_LINK.search(chunk)
        if not link:
            continue
        job_id = link.group(2)
        if job_id in jobs:
            continue
        title_m = _TITLE_ATTR.search(chunk) or _H3.search(chunk)
        title = html_to_text(title_m.group(1)) if title_m else ""
        fields = _card_fields(chunk)
        loc_raw = next((fields[l] for l in LOCATION_LABELS if l in fields), "")
        locations = _split_locations(loc_raw)
        date_m = _POSTED.search(fields.get("posted date", ""))
        jobs[job_id] = Job(
            source=NAME, company=company, job_id=job_id, title=title,
            url=f"https://{host}/jobs/{job_id}/job", locations=locations,
            posted_at=_posted(date_m.group(1) if date_m else None),
            remote=any("remote" in l.lower() for l in locations),
            # No location or date on the card: read them from the job page when it looks relevant.
            extra={"needs_detail": not locations or not date_m},
        )
    pages_m = _PAGES.search(page)
    return list(jobs.values()), int(pages_m.group(1)) if pages_m else 1


async def _get_html(session: aiohttp.ClientSession, url: str, params: dict | None = None) -> str:
    try:
        async with session.get(url, params=params, headers={"User-Agent": USER_AGENT},
                               timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 429:
                raise RateLimited(f"HTTP 429 from {url}")
            if r.status != 200:
                raise FetchError(f"HTTP {r.status} from {url}")
            return await r.text()
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise FetchError(f"{type(e).__name__} from {url}") from e


async def fetch(session, entry):
    host = entry["host"]
    search_url = f"https://{host}/jobs/search"
    found: dict[str, Job] = {}
    error = None
    for q in entry.get("queries", QUERIES):
        if error:
            break   # usually rate limiting; more requests would only make it worse
        for page in range(MAX_PAGES):
            params = {"ss": "1", "searchKeyword": q, "pr": str(page), "in_iframe": "1"}
            try:
                text = await _get_html(session, search_url, params)
            except FetchError as e:
                error = e
                break
            await asyncio.sleep(PAUSE)
            jobs, total_pages = parse_search_page(text, host, entry["name"])
            for job in jobs:
                found.setdefault(job.job_id, job)
            # Keyword search is fuzzy, so keep paging only while results still look entry level.
            if page + 1 >= total_pages or not any(job_level(j.title) for j in jobs):
                break
    if isinstance(error, RateLimited) and not found:
        raise error
    if error and not found:
        raise FetchError(f"iCIMS search failed for {entry['name']}: {error}")
    return list(found.values())


async def enrich(session, entry, job):
    """Read the job page's JSON-LD for the full description, exact date and locations."""
    text = await _get_html(session, f"https://{entry['host']}/jobs/{job.job_id}/job", {"in_iframe": "1"})
    for block in _LD_JSON.findall(text):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if data.get("@type") != "JobPosting":
            continue
        job.description = html_to_text(data.get("description"))
        job.posted_at = parse_time(data.get("datePosted")) or job.posted_at
        places = data.get("jobLocation") or []
        places = places if isinstance(places, list) else [places]
        locations = []
        for place in places:
            addr = (place or {}).get("address") or {}
            parts = [addr.get("addressLocality"), addr.get("addressRegion"),
                     COUNTRIES.get(addr.get("addressCountry"), addr.get("addressCountry"))]
            text_loc = ", ".join(p for p in parts if p and p != "UNAVAILABLE")
            if text_loc:
                locations.append(text_loc)
        if locations:
            job.locations = locations
        break
    job.extra["needs_detail"] = False
