"""The main loop: check every job source on its schedule and post new matching jobs.

Flow for each source (one company board or one community list):
    fetch -> skip jobs already seen -> filter (location, level, role)
          -> US only: check visa sponsorship -> skip cross-source duplicates -> post to Discord
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

import aiohttp
import yaml
from dotenv import load_dotenv

from .discord_post import Poster
from .filters import Filters, job_level, sponsorship_status, uk_restricted
from .models import FetchError, Job, RateLimited
from .pages import fetch_page_text, resolve_url
from .sources import load_sources
from .store import Store

log = logging.getLogger("jobbot")

ROOT = Path(__file__).resolve().parent.parent      # folder holding config.yaml
DEFAULT_INTERVAL_MIN = 10
ALERT_AFTER_FAILURES = 5                            # consecutive failures before a status alert


# ---------------------------------------------------------------------- setup

def setup_logging():
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    # Windows consoles default to a legacy encoding; job titles often contain non-ASCII text.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logfile = RotatingFileHandler(ROOT / "jobbot.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    logfile.setFormatter(fmt)
    log.setLevel(logging.INFO)
    log.addHandler(console)
    log.addHandler(logfile)


def load_settings() -> tuple[dict, list[dict]]:
    """Read config.yaml, companies.yaml and webhook URLs from .env."""
    load_dotenv(ROOT / ".env")
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    with open(ROOT / "companies.yaml", encoding="utf-8") as f:
        companies = yaml.safe_load(f) or []

    # Webhooks are secrets, so they live in .env; role IDs live in config.yaml.
    channels = cfg.setdefault("channels", {})
    for category, env_var in (("internship", "WEBHOOK_INTERNSHIPS"),
                              ("newgrad", "WEBHOOK_NEWGRAD"),
                              ("status", "WEBHOOK_STATUS")):
        channels.setdefault(category, {})
        channels[category] = channels[category] or {}
        channels[category]["webhook"] = os.getenv(env_var, "").strip()
    return cfg, companies


def summary_text(h: dict, max_names: int = 10) -> str:
    """The daily summary line. Names up to `max_names` failing sources and counts the rest."""
    names = h["failing_names"][:max_names]
    failing = ", ".join(names) or "none"
    if h["failing"] > len(names):
        failing += f", +{h['failing'] - len(names)} more"
    limited = f" {h['limited']} paused by rate limits or maintenance, will retry." if h.get("limited") else ""
    return (f"📊 Daily summary: {h['posted_today']} jobs posted today, "
            f"{h['sources']} sources tracked, {h['failing']} failing ({failing}).{limited}")


def source_key(entry: dict) -> str:
    """Unique ID for one source. Includes the board name, so several boards can share a
    company name (e.g. RBC's main, early-talent and student Workday sites)."""
    board = entry.get("site") or entry.get("slug") or entry.get("url") or ""
    return f"{entry['platform']}:{entry['name']}:{board}"


# ---------------------------------------------------------------------- bot

class JobBot:
    def __init__(self, cfg: dict, companies: list[dict], dry_run: bool):
        self.cfg = cfg
        self.dry_run = dry_run
        self.filters = Filters(cfg)
        self.sources = load_sources()
        self.backfill = timedelta(days=cfg.get("backfill_days", 0))
        if dry_run:
            # A dry run uses a throwaway in-memory database so it never affects the real one,
            # and shows at least the last day of matches (otherwise first sight posts nothing).
            self.store = Store(":memory:")
            self.backfill = max(self.backfill, timedelta(days=1))
        else:
            self.store = Store(ROOT / "jobbot.db")
        self.max_age = timedelta(days=cfg.get("max_age_days", 30))
        self.detail_limit = asyncio.Semaphore(cfg.get("detail_concurrency", 4))

        # Group companies by platform; skip entries for platforms we have no fetcher for.
        self.by_platform: dict[str, list[dict]] = defaultdict(list)
        for entry in companies:
            if entry.get("platform") in self.sources and not entry.get("disabled"):
                self.by_platform[entry["platform"]].append(entry)
            else:
                log.warning("Skipping %s: unknown platform %r", entry.get("name"), entry.get("platform"))

    # ------------------------------------------------------------------ one source

    async def check_source(self, session: aiohttp.ClientSession, entry: dict):
        """Fetch one source and post whatever is new and relevant."""
        key = source_key(entry)
        module = self.sources[entry["platform"]]
        try:
            jobs = await module.fetch(session, entry)
        except RateLimited as e:
            # The site asked us to slow down (or is down for maintenance); not a broken source.
            log.info("%s rate limited, retrying next cycle: %s", key, e)
            self.store.source_limited(key, str(e))
            return
        except (FetchError, aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError) as e:
            await self.source_failed(key, str(e))
            return

        new_keys = self.store.unseen([j.key for j in jobs])
        new_jobs = [j for j in jobs if j.key in new_keys]

        # First time we see a source: remember its current jobs without posting,
        # so adding a company doesn't flood the channel (unless backfill_days is set).
        if not self.store.is_seeded(key):
            cutoff = datetime.now(timezone.utc) - self.backfill
            recent = [j for j in new_jobs if self.backfill and j.posted_at and j.posted_at >= cutoff]
            recent_keys = {j.key for j in recent}
            quiet = [j for j in new_jobs if j.key not in recent_keys]
            self.store.mark(quiet, posted=False)
            # Not posted, but /jobbot should still find the ones that match.
            for job in quiet:
                ok, sponsorship = self.quick_match(job)
                if ok:
                    self.store.save_match(job, sponsorship, posted=False)
            new_jobs = recent
            log.info("Seeded %s with %d existing jobs", key, len(jobs))

        if new_jobs:
            await self.process_new(session, entry, module, new_jobs)
        self.store.source_ok(key, len(jobs))

    async def process_new(self, session, entry: dict, module, jobs: list[Job]):
        """Filter new jobs, then post the keepers oldest-first."""
        results = await asyncio.gather(*(self.evaluate(session, entry, module, j) for j in jobs))
        keep = [(j, s) for j, (ok, s) in zip(jobs, results) if ok]
        keep.sort(key=lambda js: js[0].posted_at or datetime.now(timezone.utc))

        # Rejected jobs are remembered too, so they aren't re-checked every cycle.
        self.store.mark([j for j, (ok, _) in zip(jobs, results) if not ok], posted=False)

        for job, sponsorship in keep:
            # The same job often appears on a company board and a community list, or once
            # per campus ("Software Engineer - NC State"). /jobbot already has the first copy.
            if self.store.already_posted(job):
                self.store.mark([job], posted=False)
                continue
            posted = await self.poster.post_job(job, sponsorship)
            if posted:
                log.info("Posted [%s] %s - %s", job.category, job.company, job.title)
            # Kept for /jobbot even if Discord refused the post.
            self.store.save_match(job, sponsorship, posted=posted)
            # Saved after each post (and even if Discord failed), so a crash or a
            # single bad job never causes repeats or blocks the rest.
            self.store.mark([job], posted=posted)

    async def evaluate(self, session, entry: dict, module, job: Job) -> tuple[bool, str | None]:
        """Return (keep?, sponsorship status). Fetches job details only when needed."""
        # Cheap title checks first, so we only fetch details for plausible jobs.
        if not (job_level(job.title) or job.extra.get("forced_category")):
            return False, None
        if not self.filters.role_ok(job.title):
            return False, None
        # Short links (vanshb03's lists): use the real address, so duplicate checks, the
        # citizenship re-screen and the Discord post all see the company's own page.
        if job.extra.get("short_url"):
            job.url = await resolve_url(session, job.url)

        # Some boards (Workday) list multi-location jobs as "3 Locations": fetch the real list.
        if job.extra.get("needs_detail") and hasattr(module, "enrich"):
            await self.fetch_details(session, entry, module, job)

        if not self.filters.classify(job):
            return False, None
        if job.posted_at and datetime.now(timezone.utc) - job.posted_at > self.max_age:
            return False, None   # an old posting that only just became visible to us

        # US jobs: drop postings that rule out visa sponsorship.
        sponsorship = None
        if job.country == "US" and self.cfg.get("us_sponsorship", "drop_no") != "off":
            if job.description is None and job.sponsorship is None:
                await self.fetch_details(session, entry, module, job)
            sponsorship = sponsorship_status(job)
            if sponsorship == "no":
                return False, sponsorship
        # UK jobs: Canadians don't need a sponsor (Youth Mobility visa); only citizenship
        # or clearance requirements rule them out.
        if job.country == "UK" and self.cfg.get("us_sponsorship", "drop_no") != "off":
            if job.description is None:
                await self.fetch_details(session, entry, module, job)
            if uk_restricted(job):
                return False, None
        return True, sponsorship

    def quick_match(self, job: Job) -> tuple[bool, str | None]:
        """The same checks as evaluate() but with no extra requests: used for the jobs a new
        source already has, which aren't posted but should still show up in /jobbot."""
        if not (job_level(job.title) or job.extra.get("forced_category")):
            return False, None
        if not self.filters.classify(job):
            return False, None
        if job.posted_at and datetime.now(timezone.utc) - job.posted_at > self.max_age:
            return False, None
        if self.cfg.get("us_sponsorship", "drop_no") == "off":
            return True, None
        if job.country == "US":
            sponsorship = sponsorship_status(job)
            return sponsorship != "no", sponsorship
        return not (job.country == "UK" and uk_restricted(job)), None

    async def fetch_details(self, session, entry, module, job: Job):
        """Fill in locations/description from the job's own page (one extra request).

        Sources without a detail API (community lists) fall back to reading the posting's
        own page, so citizenship and clearance wording can still be caught."""
        async with self.detail_limit:
            try:
                if hasattr(module, "enrich"):
                    await module.enrich(session, entry, job)
                elif hasattr(module, "fetch_description"):
                    job.description = await module.fetch_description(session, entry, job)
                else:
                    job.description = await fetch_page_text(session, job.url)
            except (FetchError, aiohttp.ClientError, asyncio.TimeoutError, KeyError) as e:
                log.debug("Detail fetch failed for %s: %s", job.url, e)

    async def source_failed(self, key: str, error: str):
        if "HTTP 429" in error:
            # A rate limit wrapped in another error: the source is fine, so don't count or alert.
            log.info("%s rate limited, retrying next cycle: %s", key, error)
            self.store.source_limited(key, error)
            return
        failures = self.store.source_failed(key, error)
        log.warning("%s failed (%d in a row): %s", key, failures, error)
        if failures >= ALERT_AFTER_FAILURES and self.store.mark_alerted(key):
            await self.poster.post_status(
                f"⚠️ `{key}` has failed {failures} checks in a row: {error[:200]}\n"
                "Check the company's job page still works; if it moved to a different job platform, update companies.yaml.")

    # ------------------------------------------------------------------ scheduling

    async def platform_loop(self, session, platform: str, entries: list[dict], once: bool):
        """Check every source of one platform, then wait for the next cycle."""
        interval = 60 * self.cfg.get("intervals", {}).get(platform, DEFAULT_INTERVAL_MIN)

        # Sources that share a rate limit (e.g. one Workday server cluster) share one allowance
        # of `concurrency` at a time; different groups are checked side by side.
        per_group = self.cfg.get("concurrency", {}).get(platform, 4)
        limits: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(per_group))
        group_of = getattr(self.sources[platform], "rate_group", lambda entry: "all")

        async def run(entry):
            async with limits[group_of(entry)]:
                await self.check_source(session, entry)

        while True:
            started = time.monotonic()
            await asyncio.gather(*(run(e) for e in entries))
            elapsed = time.monotonic() - started
            log.info("%s: checked %d sources in %.0fs", platform, len(entries), elapsed)
            if once:
                return
            await asyncio.sleep(max(30, interval - elapsed))

    async def daily_summary_loop(self):
        """Post a health summary to the status channel every day at the configured hour."""
        hour = self.cfg.get("summary_hour", 9)
        while True:
            now = datetime.now()
            target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            await asyncio.sleep((target - now).total_seconds())
            await self.poster.post_status(summary_text(self.store.health()))

    async def run(self, once: bool = False):
        connector = aiohttp.TCPConnector(limit=32)
        async with aiohttp.ClientSession(connector=connector) as session:
            self.poster = Poster(session, self.cfg["channels"], dry_run=self.dry_run)
            total = sum(len(v) for v in self.by_platform.values())
            await self.poster.post_status(f"✅ Job bot started: watching {total} sources.")

            tasks = [self.platform_loop(session, p, e, once) for p, e in self.by_platform.items()]
            if not once:
                tasks.append(self.daily_summary_loop())
                token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
                if token and not self.dry_run:
                    try:
                        from .commands import run_commands   # needs discord.py; only loaded when used
                        tasks.append(run_commands(self.store, token))
                    except ImportError:
                        # The command is optional: keep posting jobs even if discord.py is missing.
                        log.error("DISCORD_BOT_TOKEN is set but discord.py isn't installed, so /jobbot "
                                  "is off. Run deploy/setup-oracle.sh (or pip install -r requirements.txt).")
            await asyncio.gather(*tasks)


def main(argv: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(prog="jobbot", description="Post new job listings to Discord.")
    parser.add_argument("--dry-run", action="store_true", help="print matches instead of posting")
    parser.add_argument("--once", action="store_true", help="run one check cycle, then exit")
    args = parser.parse_args(argv)

    setup_logging()
    cfg, companies = load_settings()
    bot = JobBot(cfg, companies, dry_run=args.dry_run)
    try:
        asyncio.run(bot.run(once=args.once))
    except KeyboardInterrupt:
        log.info("Stopped.")
