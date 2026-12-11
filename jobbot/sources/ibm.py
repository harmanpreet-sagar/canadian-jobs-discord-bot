"""IBM careers fetcher (careers.ibm.com search).

Endpoint: POST https://www-api.ibm.com/search/api/v2 — IBM's public site-search
API (Elasticsearch query DSL) that the careers search page calls with
appId="careers", scopes=["careers2"]. No auth needed.

Relevant document fields:
  title, url (careers.ibm.com/careers/JobDetail?jobId=N), description (teaser),
  dcdate (posting date), field_keyword_05 (country name),
  field_keyword_18 (level: "Internship", "Entry Level", "Professional", ...),
  field_keyword_19 ("CITY, CC" or "Multiple Cities"), field_keyword_17 (work
  arrangement: "Remote" / "Hybrid" / ""), field_keyword_08 (job area).

Quirks: the API only returns a ~250-character description teaser, and the
JobDetail pages sit behind a bot challenge (HTTP 202 with an empty body), so
there is no fetch_description(); Job.description holds the teaser.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import aiohttp

from ..models import FetchError, Job, get_json, html_to_text, log, parse_time

NAME = "ibm"

SEARCH_URL = "https://www-api.ibm.com/search/api/v2"
PAGE_SIZE = 100
MAX_PAGES = 10
COUNTRIES = ["United States", "Canada", "United Kingdom"]
LEVELS = ["Internship", "Entry Level"]
KEYWORDS = "intern internship co-op coop \"new grad\" university graduate \"early career\" student"
SOURCE_FIELDS = ["_id", "title", "url", "description", "dcdate", "field_keyword_05",
                 "field_keyword_08", "field_keyword_17", "field_keyword_18", "field_keyword_19"]

COUNTRY_CODES = {"US": "USA", "CA": "Canada", "GB": "UK"}


def _query(offset: int) -> dict:
    # Country must match; then either the level tag says intern/entry, or the
    # title mentions an early-career keyword (some postings are tagged
    # "Professional" despite being new-grad roles).
    return {
        "appId": "careers",
        "scopes": ["careers2"],
        "query": {"bool": {
            "filter": [{"terms": {"field_keyword_05": COUNTRIES}}],
            "should": [
                {"terms": {"field_keyword_18": LEVELS}},
                {"simple_query_string": {"query": KEYWORDS, "fields": ["title"],
                                         "default_operator": "or"}},
            ],
            "minimum_should_match": 1,
        }},
        "size": PAGE_SIZE,
        "from": offset,
        "sort": [{"dcdate": "desc"}, {"_score": "desc"}],
        "lang": "zz",
        "_source": SOURCE_FIELDS,
    }


def _fmt_location(src: dict) -> str:
    country = src.get("field_keyword_05") or ""
    raw = (src.get("field_keyword_19") or "").strip()
    if not raw or raw.lower() == "multiple cities":
        return f"Multiple Cities, {country}" if country else "Multiple Cities"
    city, _, cc = raw.rpartition(",")
    cc = cc.strip()
    if not city:
        return raw.title()
    return f"{city.strip().title()}, {COUNTRY_CODES.get(cc, cc)}"


def _to_job(hit: dict, company: str) -> Job:
    src = hit["_source"]
    url = src.get("url") or ""
    job_id = (parse_qs(urlparse(url).query).get("jobId") or [hit["_id"]])[0]
    return Job(
        source=NAME,
        company=company,
        job_id=str(job_id),
        title=(src.get("title") or "").strip(),
        url=url,
        locations=[_fmt_location(src)],
        posted_at=parse_time(src.get("dcdate")),
        description=html_to_text(src.get("description")) or None,  # teaser only
        remote=(src.get("field_keyword_17") or "").lower() == "remote",
        extra={"level": src.get("field_keyword_18"), "area": src.get("field_keyword_08")},
    )


async def fetch(session: aiohttp.ClientSession, entry: dict) -> list[Job]:
    company = entry.get("name", "IBM")
    seen: dict[str, Job] = {}
    for page in range(MAX_PAGES):
        try:
            data = await get_json(session, SEARCH_URL, method="POST", json=_query(page * PAGE_SIZE))
        except FetchError as e:
            log.warning("ibm: page %d failed: %s", page, e)
            break
        hits = (data.get("hits") or {}).get("hits") or []
        for hit in hits:
            job = _to_job(hit, company)
            seen.setdefault(job.job_id, job)
        total = ((data.get("hits") or {}).get("total") or {}).get("value", 0)
        if len(hits) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= total:
            break
    return list(seen.values())
