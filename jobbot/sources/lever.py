"""Lever job boards.

Endpoint: GET https://api.lever.co/v0/postings/{slug}?mode=json  (api.eu.lever.co for EU boards)
Returns all postings in one list when no `limit` is given. An unknown slug gives 404;
a valid board with no openings gives [].

Config entry: {"name": "Palantir", "platform": "lever", "slug": "palantir"}  (add "eu": true for EU)
"""

from ..models import Job, get_json, html_to_text, parse_time

NAME = "lever"
COUNTRY = {"CA": "Canada", "US": "USA", "GB": "UK"}
ALIASES = {"CA": ("canada",), "US": ("usa", "united states", "u.s."), "GB": ("uk", "united kingdom", "england")}


async def fetch(session, entry):
    host = "api.eu.lever.co" if entry.get("eu") else "api.lever.co"
    data = await get_json(session, f"https://{host}/v0/postings/{entry['slug']}", params={"mode": "json"})
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        locs = [l for l in (cats.get("allLocations") or [cats.get("location")]) if l]

        # Locations are free text ("New York, NY"); append the posting's country code
        # for CA/US/UK so the country filter can match, unless it is already spelled out.
        code = j.get("country") or ""
        if code in COUNTRY:
            names = ALIASES[code]
            locs = [l if any(n in l.lower() for n in names) else f"{l}, {COUNTRY[code]}" for l in locs]

        # descriptionPlain/additionalPlain are plain text, but `lists` (the bullet
        # sections) only come as HTML.
        parts = [j.get("descriptionPlain"), j.get("additionalPlain")]
        parts += [f"{l.get('text', '')}: {html_to_text(l.get('content'))}" for l in j.get("lists") or []]
        desc = " ".join(" ".join(p.split()) for p in parts if p)

        jobs.append(Job(
            source=NAME, company=entry["name"], job_id=j["id"], title=(j.get("text") or "").strip(),
            url=j.get("hostedUrl", ""), locations=locs, posted_at=parse_time(j.get("createdAt")),
            description=desc, remote=j.get("workplaceType") == "remote",
        ))
    return jobs
