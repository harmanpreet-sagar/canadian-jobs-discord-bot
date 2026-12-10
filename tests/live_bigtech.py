"""Smoke test for the Big Tech career-site fetchers.

Run from the project root:
    python tests/live_bigtech.py            # all sites
    python tests/live_bigtech.py apple ibm  # just some

For each site it prints the number of jobs found, three sample titles with
locations, and whether descriptions are available (either inline from the
list endpoint or via fetch_description() on one job).
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import sys
import time
from pathlib import Path

import aiohttp

# Make the project root importable when run as a script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SITES = {
    "amazon": {"name": "Amazon", "platform": "amazon"},
    "microsoft": {"name": "Microsoft", "platform": "microsoft"},
    "google": {"name": "Google", "platform": "google"},
    "apple": {"name": "Apple", "platform": "apple"},
    "netflix": {"name": "Netflix", "platform": "netflix"},
    "ibm": {"name": "IBM", "platform": "ibm"},
}


async def test_site(session: aiohttp.ClientSession, module_name: str, entry: dict) -> None:
    mod = importlib.import_module(f"jobbot.sources.{module_name}")
    print(f"\n=== {mod.NAME} ===")
    start = time.monotonic()
    try:
        jobs = await mod.fetch(session, entry)
    except Exception as e:  # report and move on to the next site
        print(f"  FETCH FAILED: {type(e).__name__}: {e}")
        return
    print(f"  {len(jobs)} jobs in {time.monotonic() - start:.0f}s")
    for job in jobs[:3]:
        posted = job.posted_at.date() if job.posted_at else "?"
        print(f"  - {job.title} | {'; '.join(job.locations[:3])} | posted {posted}")
        print(f"    {job.url}")
    if not jobs:
        return

    # Descriptions: inline from the list endpoint, or one fetch_description() call.
    inline = sum(1 for j in jobs if j.description)
    if inline:
        print(f"  descriptions: inline for {inline}/{len(jobs)} jobs "
              f"(e.g. {len(jobs[0].description or '')} chars)")
    elif hasattr(mod, "fetch_description"):
        try:
            text = await mod.fetch_description(session, entry, jobs[0])
            print(f"  descriptions: fetch_description OK ({len(text)} chars): {text[:120]!r}...")
        except Exception as e:
            print(f"  descriptions: fetch_description FAILED: {type(e).__name__}: {e}")
    else:
        print("  descriptions: none available")


async def main(names: list[str]) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    async with aiohttp.ClientSession() as session:
        for name in names:
            await test_site(session, name, SITES[name])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or list(SITES)))
