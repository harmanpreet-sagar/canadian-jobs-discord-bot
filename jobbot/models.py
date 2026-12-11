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
    def url_key(self) -> str:
        """The apply link without query string, language prefix or /apply suffix.

        Community lists often link straight to the company board, so the same
        link from two sources means the same job.
        """
        u = self.url.lower().split("?")[0].split("#")[0].rstrip("/")
        u = re.sub(r"^https?://(www\.)?", "", u)
        u = re.sub(r"/(en-us|fr-ca|en)/", "/", u)
        return re.sub(r"/apply$", "", u)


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
                if r.status != 200:
                    raise FetchError(f"HTTP {r.status} from {url}")
                return await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            if attempt < retries:
                await asyncio.sleep(delay)
                delay *= 2
                continue
            raise FetchError(f"{type(e).__name__} from {url}") from e
    raise FetchError(f"gave up on {url}")
