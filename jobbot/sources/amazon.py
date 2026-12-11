"""Amazon (amazon.jobs) fetcher.

Endpoint: GET https://www.amazon.jobs/en/search.json — the JSON API behind the
amazon.jobs search page. No auth, cookies or tokens needed.

Useful params:
  base_query                 keyword search
  normalized_country_code[]  ISO-3 country filter (repeatable: USA, CAN)
  business_category[]        "studentprograms" = Amazon's student/early-career bucket
  result_limit / offset      page size (max 100) and offset
The list response already contains the full description and qualifications,
so no fetch_description() is needed.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import aiohttp

from ..models import FetchError, Job, get_json, html_to_text, log

NAME = "amazon"

SEARCH_URL = "https://www.amazon.jobs/en/search.json"
BASE_URL = "https://www.amazon.jobs"
PAGE_SIZE = 100
MAX_PAGES = 10
COUNTRIES = ["USA", "CAN", "GBR"]

# Keyword searches, plus one category-only search (query None) for the
# "studentprograms" business category, which catches early-career titles
# that don't contain any of the keywords.
QUERIES = ["intern", "internship", "co-op", "new grad", "university",
           "graduate", "early career"]

COUNTRY_NAMES = {"US": "USA", "CA": "Canada", "GB": "UK"}


def _parse_posted(value: str | None) -> datetime | None:
    # Format is "December  8, 2026" (note the double space for 1-digit days).
    if not value:
        return None
    try:
        dt = datetime.strptime(re.sub(r"\s+", " ", value.strip()), "%B %d, %Y")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _locations(raw: dict) -> tuple[list[str], bool]:
    """Build "City, ST, Country" strings from the `locations` field.

    `locations` is a list of JSON-encoded strings, one per office; fall back to
    `normalized_location` when it is missing or unparseable.
    """
    out, remote = [], False
    for item in raw.get("locations") or []:
        try:
            loc = json.loads(item) if isinstance(item, str) else item
        except ValueError:
            continue
        if (loc.get("type") or "").upper() == "REMOTE":
            remote = True
        iso2 = loc.get("countryIso2a") or ""
        country = COUNTRY_NAMES.get(iso2, loc.get("normalizedCountryName") or iso2)
        parts = [loc.get("normalizedCityName") or loc.get("city"), loc.get("region"), country]
        text = ", ".join(p for p in parts if p)
        if text and text not in out:
            out.append(text)
    if not out and raw.get("normalized_location"):
        out.append(raw["normalized_location"])
    return out, remote


def _to_job(raw: dict, company: str) -> Job:
    locations, remote = _locations(raw)
    desc_parts = [raw.get("description"),
                  "Basic qualifications: " + raw["basic_qualifications"] if raw.get("basic_qualifications") else None,
                  "Preferred qualifications: " + raw["preferred_qualifications"] if raw.get("preferred_qualifications") else None]
    return Job(
        source=NAME,
        company=company,
        job_id=str(raw.get("id_icims") or raw.get("id")),
        title=raw.get("title", "").strip(),
        url=BASE_URL + raw.get("job_path", ""),
        locations=locations,
        posted_at=_parse_posted(raw.get("posted_date")),
        description=html_to_text(" ".join(p for p in desc_parts if p)) or None,
        remote=remote,
        extra={"business_category": raw.get("business_category"),
               "job_category": raw.get("job_category")},
    )


async def _search(session: aiohttp.ClientSession, extra_params: list[tuple[str, str]]) -> list[dict]:
    """Page through one search until results run out or MAX_PAGES is hit."""
    results = []
    for page in range(MAX_PAGES):
        params = [("result_limit", str(PAGE_SIZE)), ("offset", str(page * PAGE_SIZE)),
                  ("sort", "recent")]
        params += [("normalized_country_code[]", c) for c in COUNTRIES] + extra_params
        data = await get_json(session, SEARCH_URL, params=params)
        jobs = data.get("jobs") or []
        results.extend(jobs)
        if len(jobs) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= data.get("hits", 0):
            break
    return results


async def fetch(session: aiohttp.ClientSession, entry: dict) -> list[Job]:
    company = entry.get("name", "Amazon")
    searches = [[("base_query", q)] for q in QUERIES]
    searches.append([("business_category[]", "studentprograms")])

    seen: dict[str, Job] = {}
    for params in searches:
        try:
            raws = await _search(session, params)
        except FetchError as e:
            log.warning("amazon: search %s failed: %s", params, e)
            continue
        for raw in raws:
            job = _to_job(raw, company)
            seen.setdefault(job.job_id, job)
    return list(seen.values())
