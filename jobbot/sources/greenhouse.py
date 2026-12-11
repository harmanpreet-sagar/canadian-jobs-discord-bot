"""Greenhouse job boards.

Endpoint: GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true
Returns every open posting in one response (no pagination). With content=true each job
carries its HTML description (double-encoded), so large boards are a few MB.

Config entry: {"name": "Stripe", "platform": "greenhouse", "slug": "stripe"}
"""

import re

from ..models import Job, get_json, html_to_text, parse_time

NAME = "greenhouse"

# Boards join several locations into one string, e.g. "San Francisco, CA • New York, NY".
_SPLIT = re.compile(r"\s*(?:[•|;]|\s/\s)\s*")
_JUNK = {"", "n/a", "na", "tbd", "multiple locations"}

# Countries are spelled several ways across postings; treat these as the same.
_ALIASES = [("us", "usa", "u.s.", "united states", "united states of america"), ("canada",),
            ("uk", "gb", "united kingdom", "great britain", "england", "scotland", "wales")]  # not "CA": that is usually California


def _mentions(text: str, country: str) -> bool:
    """True if `text` already names `country` (or an alias of it) as a whole word."""
    names = next((a for a in _ALIASES if country.lower() in a), (country.lower(),))
    return any(re.search(rf"(?<![\w.]){re.escape(n)}(?![\w.])", text.lower()) for n in names)


def _office_region(office: dict) -> str:
    """Office names are often regions like "Canada Locations" or "US"; drop the suffix."""
    name = office.get("location") or office.get("name") or ""
    return re.sub(r"\s+(?:locations?|offices?)$", "", name.strip(), flags=re.I)


def _locations(j: dict) -> list[str]:
    raw = (j.get("location") or {}).get("name") or ""
    locs = [p for p in _SPLIT.split(raw) if p.lower() not in _JUNK]
    regions = [r for r in map(_office_region, j.get("offices") or []) if r.lower() not in _JUNK]

    # Some boards (e.g. Stripe) give a bare city ("Toronto") and put the country only in
    # the office name. With one office we can qualify the city; otherwise list them.
    if len(regions) == 1 and len(locs) == 1 and not _mentions(locs[0], regions[0]):
        locs = [f"{locs[0]}, {regions[0]}"]
    else:
        for r in regions:
            if not any(_mentions(l, r) for l in locs):
                locs.append(r)
    return list(dict.fromkeys(locs))


async def fetch(session, entry):
    data = await get_json(session, f"https://boards-api.greenhouse.io/v1/boards/{entry['slug']}/jobs",
                          params={"content": "true"})
    jobs = []
    for j in data.get("jobs", []):
        locs = _locations(j)
        jobs.append(Job(
            source=NAME, company=entry["name"], job_id=str(j["id"]), title=(j.get("title") or "").strip(),
            url=j.get("absolute_url", ""), locations=locs,
            posted_at=parse_time(j.get("first_published") or j.get("updated_at")),
            description=html_to_text(j.get("content")),
            remote="remote" in " ".join(locs).lower(),
        ))
    return jobs
