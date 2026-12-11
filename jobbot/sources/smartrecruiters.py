"""SmartRecruiters public postings API.

List:   GET https://api.smartrecruiters.com/v1/companies/{id}/postings?limit=100&offset=N&country=ca
Detail: GET <posting["ref"]>  (jobAd.sections hold the HTML description)

The list has no descriptions, so fetch_description() costs one extra request per job.
An unknown company id returns 200 with totalFound=0 rather than 404, so check new ids.
Big employers (Bosch ~5000 postings) are filtered server-side by country to keep the
number of pages small.

Config entry: {"name": "Bosch", "platform": "smartrecruiters", "slug": "BoschGroup"}
Optional "countries": ["ca", "us", "gb"] (default); [] fetches every country.
"""

from ..models import Job, get_json, html_to_text, parse_time

NAME = "smartrecruiters"
COUNTRY = {"ca": "Canada", "us": "USA", "gb": "UK"}
PAGE = 100          # API maximum
MAX_JOBS = 2000     # per country, as a safety cap on pagination


def _location(loc: dict) -> str:
    # fullLocation is already readable ("Owatonna, MN, United States"); fall back to parts.
    text = loc.get("fullLocation") or ", ".join(filter(None, [
        loc.get("city"), loc.get("region"),
        COUNTRY.get((loc.get("country") or "").lower(), (loc.get("country") or "").upper())]))
    if loc.get("remote") and "remote" not in text.lower():
        text = f"Remote, {text}" if text else "Remote"
    return text


async def _postings(session, company_id, country):
    """Page through the postings list for one country filter (None = all)."""
    offset = 0
    while offset < MAX_JOBS:
        params = {"limit": PAGE, "offset": offset}
        if country:
            params["country"] = country
        data = await get_json(session, f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings",
                              params=params)
        content = data.get("content") or []
        for j in content:
            yield j
        offset += len(content)
        if not content or offset >= data.get("totalFound", 0):
            break


async def fetch(session, entry):
    company_id = entry["slug"]
    jobs: dict[str, Job] = {}
    for country in entry.get("countries", ["ca", "us", "gb"]) or [None]:
        async for j in _postings(session, company_id, country):
            loc = j.get("location") or {}
            text = _location(loc)
            jobs[str(j["id"])] = Job(
                source=NAME, company=entry["name"], job_id=str(j["id"]), title=(j.get("name") or "").strip(),
                url=f"https://jobs.smartrecruiters.com/{company_id}/{j['id']}",
                locations=[text] if text else [],
                posted_at=parse_time(j.get("releasedDate")), remote=bool(loc.get("remote")),
                extra={"ref": j.get("ref")},
            )
    return list(jobs.values())


async def fetch_description(session, entry, job):
    if not job.extra.get("ref"):
        return ""
    data = await get_json(session, job.extra["ref"])
    sections = (data.get("jobAd") or {}).get("sections") or {}
    # Sections: companyDescription, jobDescription, qualifications, additionalInformation.
    return " ".join(filter(None, (html_to_text((s or {}).get("text")) for s in sections.values())))
