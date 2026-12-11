"""Ashby job boards.

Endpoint: GET https://api.ashbyhq.com/posting-api/job-board/{slug}
Returns every listed job in one response, including descriptionPlain. Large boards
(OpenAI ~900 jobs) are ~15 MB, so keep the poll interval for those reasonable.

Config entry: {"name": "Ramp", "platform": "ashby", "slug": "ramp"}
"""

import re

from ..models import Job, get_json, parse_time

NAME = "ashby"

# Countries are spelled several ways across postings; treat these as the same.
_ALIASES = [("us", "usa", "u.s.", "united states", "united states of america"), ("canada",),
            ("uk", "gb", "united kingdom", "great britain", "england", "scotland", "wales")]  # not "CA": that is usually California


def _mentions(text: str, country: str) -> bool:
    """True if `text` already names `country` (or an alias of it) as a whole word."""
    names = next((a for a in _ALIASES if country.lower() in a), (country.lower(),))
    return any(re.search(rf"(?<![\w.]){re.escape(n)}(?![\w.])", text.lower()) for n in names)


def _with_country(loc: str | None, address: dict | None) -> str:
    """Location names are free text ("Toronto"); add the structured country if missing."""
    name = (loc or "").strip()
    country = ((address or {}).get("postalAddress") or {}).get("addressCountry") or ""
    if name and country and not _mentions(name, country):
        return f"{name}, {country}"
    return name


async def fetch(session, entry):
    data = await get_json(session, f"https://api.ashbyhq.com/posting-api/job-board/{entry['slug']}",
                          params={"includeCompensation": "false"})
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [_with_country(j.get("location"), j.get("address"))]
        locs += [_with_country(s.get("location"), s.get("address")) for s in j.get("secondaryLocations") or []]
        jobs.append(Job(
            source=NAME, company=entry["name"], job_id=j["id"], title=(j.get("title") or "").strip(),
            url=j.get("jobUrl", ""), locations=list(dict.fromkeys(l for l in locs if l)),
            posted_at=parse_time(j.get("publishedAt")),
            description=" ".join((j.get("descriptionPlain") or "").split()),
            remote=bool(j.get("isRemote")),
        ))
    return jobs
