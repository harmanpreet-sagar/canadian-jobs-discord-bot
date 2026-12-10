"""Frogg Canadian internships list (a community list refreshed about every 30 minutes).

Each row: {company, role, location, term, link, date_posted, status: "open"|"closed", ...}
Config entry: {"name": "Frogg Canadian Internships", "platform": "frogg", "category": "internship", "url": "..."}
"""

import hashlib

from ..models import Job, get_json, parse_time

NAME = "frogg"


async def fetch(session, entry):
    data = await get_json(session, entry["url"])
    jobs = []
    for row in data if isinstance(data, list) else []:
        if row.get("status") != "open" or not row.get("link"):
            continue
        # Rows have no ID of their own, so the apply link identifies the job.
        job_id = hashlib.sha1(row["link"].encode()).hexdigest()[:16]
        jobs.append(Job(
            source=NAME, company=row.get("company", "?"), job_id=job_id, title=row.get("role", ""),
            # Several locations arrive joined as "Toronto, ON, Canada; Vancouver, BC, Canada".
            url=row["link"], locations=[l.strip() for l in (row.get("location") or "").split(";") if l.strip()],
            posted_at=parse_time(row.get("date_posted")),
            extra={"forced_category": entry.get("category"), "term": row.get("term")},
        ))
    return jobs
