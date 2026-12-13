"""Shared data types and HTTP helpers used by every source."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import aiohttp

log = logging.getLogger("jobbot")

USER_AGENT = "Mozilla/5.0 (compatible; jobbot/1.0; personal job alerts)"


# Title pieces: "Engineer - Mines Spring 2027", "Engineer (University of Dayton)", "Engineer, Penn State".
RX_TITLE_PARTS = re.compile(r"\s+[-–—|]\s+|\s*[(),]\s*")
RX_SCHOOL = re.compile(
    r"\b(university|college|institute|polytechnic|campus|mines|\w+ state(?! street))\b", re.I)
# Query parameters that track where a click came from or how a page displays, not which job.
IGNORED_URL_PARAMS = {
    "ref", "src", "source", "gh_src", "lever-source", "lever-origin", "lang", "locale", "icims",
    "mode", "embed", "in_iframe", "mobile", "needsredirect", "nl", "fr", "ats", "s", "iis",
    "iisn", "shared", "t", "domain", "jobpipeline", "trid", "codes",
}
RX_TERM_WORDS = re.compile(r"\b(summer|fall|autumn|winter|spring)?\s*20\d\d\b", re.I)


@dataclass
class Job:
    source: str                 # platform name, e.g. "greenhouse", "amazon"
    company: str                # display name, e.g. "Shopify"
    job_id: str                 # the platform's own ID for the posting
    title: str
    url: str                    # page where the user can read and apply
    locations: list[str] = field(default_factory=list)
    posted_at: datetime | None = None   # timezone-aware UTC when known
    description: str | None = None      # plain text, when the list API includes it
    remote: bool = False
    sponsorship: str | None = None      # "yes" / "no" / None, when the source states it
    extra: dict = field(default_factory=dict)  # source-specific data for fetch_description

    # Filled in by the pipeline
    country: str | None = None   # "CA" or "US"
    category: str | None = None  # "internship" or "newgrad"
    term: str | None = None      # e.g. "Summer 2027"

    @property
    def key(self) -> str:
        return f"{self.source}:{self.company.lower()}:{self.job_id}"

    @property
    def fuzzy_key(self) -> str:
        """Same company + title + first location => same job across sources."""
        norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
        loc = norm(self.locations[0]) if self.locations else ""
        return f"{norm(self.company)}|{norm(self.title)}|{loc}"

    @property
    def campus_key(self) -> tuple[str, bool]:
        """(company + title without any school or term suffix, whether a school was removed).

        Some employers post one copy per campus ("Entry Level Software Engineer - NC State
        Spring 2027", "... - University of Dayton"); they all share this key. The flag keeps
        ordinary same-title jobs in different cities apart: they only match a campus copy.
        """
        norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
        parts = [p for p in RX_TITLE_PARTS.split(self.title) if p and p.strip()]
        kept = [p for p in parts if not RX_SCHOOL.search(p)]
        base = RX_TERM_WORDS.sub(" ", " ".join(kept or parts))
        return f"{norm(self.company)}|{norm(base)}", len(kept) < len(parts)

    @property
    def url_key(self) -> str:
        """The apply link without query string, language prefix or /apply suffix.

        Community lists often link straight to the company board, so the same
        link from two sources means the same job.
        """
        u, _, query = self.url.lower().split("#")[0].partition("?")
        u = re.sub(r"^https?://(www\.)?", "", u.rstrip("/"))
        u = re.sub(r"/(en-us|fr-ca|en)/", "/", u)
        u = re.sub(r"^job-boards\.greenhouse\.io/", "boards.greenhouse.io/", u)
        u = re.sub(r"/(apply|application)$", "", u)
        # Keep the query parameters that identify the job ("?gh_jid=123", "?jobId=148560"),
        # or every job on boards like Waymo's or IBM's would share one key. Tracking and
        # display parameters ("?utm_source=Simplify&ref=Simplify", "?lang=en-us") are dropped.
        keep = sorted(p for p in query.split("&")
                      if "=" in p and p.split("=")[0] not in IGNORED_URL_PARAMS
                      and not p.startswith("utm_"))
        return u + ("?" + "&".join(keep) if keep else "")


def html_to_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)          # Greenhouse double-encodes HTML
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def parse_time(value) -> datetime | None:
    """Accept ISO strings, epoch seconds or epoch milliseconds."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            if value > 1e11:
                value /= 1000
            return datetime.fromtimestamp(value, tz=timezone.utc)
        s = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


class FetchError(Exception):
    pass


class RateLimited(FetchError):
    """The site answered "too many requests". The source is fine; try again next cycle."""


async def get_json(session: aiohttp.ClientSession, url: str, *, method: str = "GET",
                   retries: int = 2, **kwargs):
    """Fetch JSON with retries and backoff on 429/5xx. Raises FetchError on failure."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **kwargs.pop("headers", {})}
    delay = 2.0
    for attempt in range(retries + 1):
        try:
            async with session.request(method, url, headers=headers,
                                       timeout=aiohttp.ClientTimeout(total=30), **kwargs) as r:
                if r.status == 429 or r.status >= 500:
                    retry_after = r.headers.get("Retry-After")
                    wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
                    if attempt < retries:
                        await asyncio.sleep(min(wait, 60))
                        delay *= 2
                        continue
                if r.status == 429:
                    raise RateLimited(f"HTTP 429 from {url}")
                # Sites down for planned maintenance (Workday does this most weekends) redirect
                # to a status page. The source isn't broken, so treat it like a rate limit.
                if "maintenance" in str(r.url).lower():
                    raise RateLimited(f"down for maintenance: {url}")
                if r.status != 200:
                    raise FetchError(f"HTTP {r.status} from {url}")
                try:
                    return await r.json(content_type=None)
                except ValueError as e:     # an HTML error page instead of JSON
                    raise FetchError(f"not JSON from {url}") from e
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            if attempt < retries:
                await asyncio.sleep(delay)
                delay *= 2
                continue
            raise FetchError(f"{type(e).__name__} from {url}") from e
    raise FetchError(f"gave up on {url}")
