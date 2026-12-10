"""Live smoke test for the ATS / GitHub sources against real endpoints.

Run from the project root:  python tests/live_sources.py [platform ...]
e.g. `python tests/live_sources.py workday` tests only Workday.

For each sample entry it calls fetch(), prints the count and three sample jobs, and runs
sanity checks (unique ids, aware datetimes, no HTML in descriptions, readable locations).
Workday also runs enrich() on a multi-location and a normal job; SmartRecruiters runs
fetch_description(). Requests are sequential to stay polite.
"""

import asyncio
import importlib
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiohttp  # noqa: E402


SAMPLES = [
    {"name": "Stripe", "platform": "greenhouse", "slug": "stripe"},
    {"name": "Databricks", "platform": "greenhouse", "slug": "databricks"},
    {"name": "Figma", "platform": "greenhouse", "slug": "figma"},
    {"name": "Palantir", "platform": "lever", "slug": "palantir"},
    {"name": "Zoox", "platform": "lever", "slug": "zoox"},
    {"name": "Ramp", "platform": "ashby", "slug": "ramp"},
    {"name": "Cohere", "platform": "ashby", "slug": "cohere"},
    {"name": "Wealthsimple", "platform": "ashby", "slug": "wealthsimple"},
    {"name": "Bosch", "platform": "smartrecruiters", "slug": "BoschGroup"},
    {"name": "Ubisoft", "platform": "smartrecruiters", "slug": "Ubisoft2"},
    {"name": "RBC", "platform": "workday", "tenant": "rbc", "host": "wd3", "site": "RBCGLOBAL1"},
    {"name": "TD", "platform": "workday", "tenant": "td", "host": "wd3", "site": "TD_Bank_Careers"},
    {"name": "NVIDIA", "platform": "workday", "tenant": "nvidia", "host": "wd5", "site": "NVIDIAExternalCareerSite"},
    {"name": "SimplifyJobs New Grad", "platform": "github", "category": "newgrad",
     "url": "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"},
    {"name": "SimplifyJobs Internships", "platform": "github", "category": "internship",
     "url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json"},
]

HTML = re.compile(r"<[a-z/][^>]*>|&(?:[a-z]+|#\d+);", re.I)


def show(job):
    posted = job.posted_at.isoformat() if job.posted_at else None
    desc = len(job.description) if job.description else 0
    print(f"    {job.title} | {job.locations} | {posted} | {job.url} | desc={desc}")


def check(entry, jobs) -> list[str]:
    """Return a list of human-readable problems found in a fetch() result."""
    problems = []
    keys = [j.key for j in jobs]
    if len(set(keys)) != len(keys):
        problems.append(f"{len(keys) - len(set(keys))} duplicate job keys")
    for j in jobs:
        if not j.url.startswith("http"):
            problems.append(f"bad url {j.url!r} ({j.title})")
        if j.posted_at and (not isinstance(j.posted_at, datetime) or j.posted_at.tzinfo is None):
            problems.append(f"naive posted_at for {j.title}")
        if j.description and HTML.search(j.description):
            problems.append(f"HTML left in description of {j.title}: {HTML.search(j.description).group()}")
        if any(HTML.search(l) or not l.strip() for l in j.locations):
            problems.append(f"odd location {j.locations} ({j.title})")
    missing_date = sum(1 for j in jobs if not j.posted_at)
    if jobs and entry["platform"] != "github" and missing_date:
        problems.append(f"{missing_date}/{len(jobs)} jobs without posted_at")
    return problems[:8]


async def extras(session, mod, entry, jobs):
    """Exercise the optional per-job hooks."""
    if hasattr(mod, "enrich"):
        multi = next((j for j in jobs if j.extra.get("needs_detail")), None)
        normal = next((j for j in jobs if not j.extra.get("needs_detail")), None)
        for label, job in (("multi-location", multi), ("normal", normal)):
            if job:
                await mod.enrich(session, entry, job)
                print(f"  enrich({label}):")
                show(job)
                if job.description and HTML.search(job.description):
                    print("    !! HTML in enriched description")
    if hasattr(mod, "fetch_description") and jobs:
        text = await mod.fetch_description(session, entry, jobs[0])
        print(f"  fetch_description: {len(text)} chars, html={bool(HTML.search(text))}: {text[:120]!r}")


async def main(platforms):
    # Import only the modules under test, not every module in jobbot/sources.
    sources = {e["platform"]: importlib.import_module(f"jobbot.sources.{e['platform']}") for e in SAMPLES}
    failures = 0
    async with aiohttp.ClientSession() as session:
        for entry in SAMPLES:
            if platforms and entry["platform"] not in platforms:
                continue
            mod = sources[entry["platform"]]
            print(f"\n== {entry['platform']} / {entry['name']}")
            t0 = asyncio.get_running_loop().time()
            try:
                jobs = await mod.fetch(session, entry)
            except Exception as e:  # report and keep going with the other samples
                failures += 1
                print(f"  FETCH FAILED: {type(e).__name__}: {e}")
                continue
            print(f"  {len(jobs)} jobs in {asyncio.get_running_loop().time() - t0:.1f}s")
            for j in jobs[:3]:
                show(j)
            for p in check(entry, jobs):
                print(f"  !! {p}")
            try:
                await extras(session, mod, entry, jobs)
            except Exception as e:
                failures += 1
                print(f"  EXTRA FAILED: {type(e).__name__}: {e}")
    print(f"\nDone, {failures} failure(s).")
    return failures


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main(sys.argv[1:])) else 0)
