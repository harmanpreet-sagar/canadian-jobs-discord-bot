"""Fixes from the first full day of posts (Dec 11, 2026), using the real jobs that went wrong.

Covers: stricter filters, the US citizenship re-screen for community-list jobs, one post per
campus, /jobbot listing jobs that weren't posted, and the daily summary's "+N more".
"""

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from jobbot.app import JobBot, summary_text
from jobbot.filters import Filters, term_started
from jobbot.models import Job
from jobbot.store import Store

FILTERS = Filters({"countries": ["CA", "US", "UK"]})


def job(title, locations=("Toronto, ON, Canada",), url="https://example.com/jobs/1",
        company="Acme", category=None, term=None, job_id="1", sponsorship=None, days_old=0.5):
    extra = {"forced_category": category, "term": term} if category else {}
    return Job(source="github", company=company, job_id=job_id, title=title, url=url,
               locations=list(locations), sponsorship=sponsorship, extra=extra,
               posted_at=datetime.now(timezone.utc) - timedelta(days=days_old))


# ------------------------------------------------------------------ filters

@pytest.mark.parametrize("title, url, category", [
    # UK apprenticeships (school-leaver schemes)
    ("Software Development Engineer Apprentice",
     "https://amazon.jobs/en/jobs/10626785/software-development-engineer-apprentice-42-month", "internship"),
    ("Data Analyst Apprentice - Supply Chain Insights", "https://example.com/1", "internship"),
    # Only for interns who worked there before
    ("Electrical Engineer Intern",
     "https://starfish.wd501.myworkdayjobs.com/Careers/job/Huntsville-AL/"
     "Electrical-Engineering-Intern---Summer-2027---Returning-Interns-Only_R2285", "internship"),
    # PhD-only
    ("Machine Learning PhD Intern - LLMs & Generative AI", "https://example.com/2", "internship"),
    ("AI Researcher New Grad - PhD", "https://example.com/3", "newgrad"),
    ("Data Science Intern - MS/PhD", "https://example.com/4", "internship"),
    # Shift work
    ("Engineering Specialist I-II (depending on exp) C shift, Sunday- Tuesday, every other "
     "Saturday 6pm-6am", "https://jobs.smartrecruiters.com/BoschGroup/744000166757109", "newgrad"),
    # Senior level only visible in the link
    ("Product – Platform & Enterprise Full Stack Software Engineer",
     "https://bnsf.jobs2web.com/job/REMOTE-Product,-Platform-&-Enterprise-Full-Stack-Software-"
     "Engineer-III-(Remote-US)-US-76131/1413334400/?ats=successfactors", "newgrad"),
    # Not tech
    ("2027 Analyst I, Global Markets", "https://example.com/5", None),
    ("Associate Business developer, Data Centre Supply Solutions (DCSS)", "https://example.com/6", "newgrad"),
    ("Associate Manufacturing Engineer", "https://example.com/7", "newgrad"),
])
def test_rejected(title, url, category):
    assert not FILTERS.classify(job(title, url=url, category=category))


@pytest.mark.parametrize("title, category", [
    # Data roles are wanted, even without another tech word.
    ("Data Surveyor", "newgrad"),
    ("Field Data Researcher", "newgrad"),
    ("Martech & Data Intelligence Coordinator", "newgrad"),
    # PhD alongside undergrads is fine; ordinary roles still pass.
    ("Research Intern (BS/MS/PhD)", "internship"),
    ("Software Engineer Intern", "internship"),
    ("Manufacturing Software Engineer", "newgrad"),
    ("Software Engineer II, New Grad", None),
])
def test_still_accepted(title, category):
    assert FILTERS.classify(job(title, category=category))


def test_terms_that_already_started_are_dropped():
    today = date(2026, 12, 12)
    assert term_started("Summer 2026", today)
    assert term_started("Fall 2026", today)
    assert not term_started("Winter 2027", today)
    assert not term_started("Summer 2027", today)
    assert not term_started(None, today)
    # A Simplify term on a job whose title has none (GDIT, McGill).
    assert not FILTERS.classify(job("AI/ML Associate Intern", category="internship", term="Summer 2026"))


# ------------------------------------------------------------------ citizenship re-screen

def make_bot(store=None):
    bot = JobBot.__new__(JobBot)          # skip __init__: no config files or network
    bot.cfg = {"us_sponsorship": "drop_no", "countries": ["CA", "US", "UK"]}
    bot.filters = FILTERS
    bot.store = store or Store(":memory:")
    bot.max_age = timedelta(days=7)
    bot.backfill = timedelta(0)
    bot.detail_limit = asyncio.Semaphore(4)
    return bot


class CommunityList:
    """A source with no detail API, like the SimplifyJobs list."""
    NAME = "github"

    def __init__(self, jobs):
        self.jobs = jobs

    async def fetch(self, session, entry):
        return self.jobs


def test_us_community_job_is_rescreened_from_its_page(monkeypatch):
    pages = {
        "https://job-boards.greenhouse.io/rocketlab/jobs/8232634003":
            "Flight Software Intern. U.S. citizenship is required for this role.",
        "https://job-boards.greenhouse.io/acme/jobs/2": "Build things. We sponsor visas.",
    }

    async def fake_page_text(session, url):
        return pages[url]

    monkeypatch.setattr("jobbot.app.fetch_page_text", fake_page_text)
    bot = make_bot()
    rocket = job("Flight Software Intern", ["Long Beach, CA"], url=list(pages)[0], category="internship")
    other = job("Software Engineer Intern", ["Austin, TX"], url=list(pages)[1], category="internship", job_id="2")
    module = CommunityList([])
    assert asyncio.run(bot.evaluate(None, {}, module, rocket)) == (False, "no")
    assert asyncio.run(bot.evaluate(None, {}, module, other)) == (True, "yes")


def test_canadian_jobs_are_not_rescreened(monkeypatch):
    # Defence roles in Canada are fine, so Canadian jobs never need the page.
    async def fail(session, url):
        raise AssertionError("should not fetch")

    monkeypatch.setattr("jobbot.app.fetch_page_text", fail)
    j = job("Software Engineer Intern - Defence Systems", category="internship")
    assert asyncio.run(make_bot().evaluate(None, {}, CommunityList([]), j))[0]


# ------------------------------------------------------------------ one post per campus

def test_campus_copies_are_posted_once():
    store = Store(":memory:")
    mines = job("Entry Level Software Engineer - Mines Spring 2027", company="DMC Engineering", job_id="1")
    store.mark([mines], posted=True)
    for n, title in enumerate(["Entry Level Software Engineer - NC State Spring 2027",
                               "Entry Level Software Engineer - University of Dayton",
                               "Entry Level Software Engineer"], start=2):
        assert store.already_posted(job(title, ["Chicago, IL"], company="DMC Engineering",
                                        url=f"https://example.com/{n}", job_id=str(n)))


def test_same_title_in_another_city_is_not_a_campus_copy():
    store = Store(":memory:")
    store.mark([job("Software Engineer Intern", ["Overland Park, KS"], company="T-Mobile")], posted=True)
    atlanta = job("Software Engineer Intern", ["Atlanta, GA"], company="T-Mobile",
                  url="https://example.com/2", job_id="2")
    assert not store.already_posted(atlanta)


# ------------------------------------------------------------------ /jobbot lists unposted jobs

def test_jobs_a_new_source_already_had_show_in_jobbot():
    store = Store(":memory:")
    bot = make_bot(store)
    module = CommunityList([
        job("Software Engineer Intern", category="internship", job_id="1"),
        job("Office Assistant", category="internship", job_id="2", url="https://example.com/2"),
    ])
    bot.sources = {"github": module}
    asyncio.run(bot.check_source(None, {"platform": "github", "name": "Simplify", "url": "x"}))
    # Nothing is posted on first sight, but the matching job is in the lookup table.
    assert [j["title"] for j in store.recent_posts(3)] == ["Software Engineer Intern"]


def test_lookup_keeps_one_copy_per_job():
    store = Store(":memory:")
    a = job("Software Engineer Intern", url="https://boards.greenhouse.io/acme/jobs/9")
    b = job("Software Engineer Intern", url="https://boards.greenhouse.io/acme/jobs/9?gh_src=list", job_id="x")
    a.country = b.country = "CA"
    store.save_match(a, None, posted=True)
    store.save_match(b, None, posted=False)
    assert len(store.recent_posts(3)) == 1


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE seen (key TEXT PRIMARY KEY, fuzzy_key TEXT, url_key TEXT,
                           posted INTEGER NOT NULL DEFAULT 0, first_seen REAL NOT NULL);
        CREATE TABLE posts (key TEXT PRIMARY KEY, company TEXT NOT NULL, title TEXT NOT NULL,
                            url TEXT NOT NULL, locations TEXT NOT NULL, country TEXT, category TEXT,
                            sponsorship TEXT, job_date REAL NOT NULL);
    """)
    db.close()
    store = Store(path)
    store.mark([job("Software Engineer Intern")], posted=True)
    store.save_match(job("Software Engineer Intern"), None)
    assert len(store.recent_posts(3)) == 1


# ------------------------------------------------------------------ daily summary

def test_summary_counts_sources_it_leaves_out():
    names = [f"workday:Company {n}:site" for n in range(25)]
    text = summary_text({"posted_today": 102, "sources": 254, "failing": 38, "failing_names": names})
    assert "+28 more" in text and text.count("workday:") == 10
    text = summary_text({"posted_today": 5, "sources": 254, "failing": 0, "failing_names": []})
    assert "(none)" in text and "more" not in text


@pytest.mark.parametrize("url, api", [
    ("https://boseallaboutme.wd503.myworkdayjobs.com/Bose_Careers/job/US-MA---Framingham/"
     "Audio-Machine-Learning-Research-Intern---Summer-2027_R29455",
     "https://boseallaboutme.wd503.myworkdayjobs.com/wday/cxs/boseallaboutme/Bose_Careers/job/"
     "US-MA---Framingham/Audio-Machine-Learning-Research-Intern---Summer-2027_R29455"),
    ("https://cmegroup.wd1.myworkdayjobs.com/en-US/cme_careers/job/Chicago---20-S-Wacker/X_35121",
     "https://cmegroup.wd1.myworkdayjobs.com/wday/cxs/cmegroup/cme_careers/job/Chicago---20-S-Wacker/X_35121"),
    ("https://job-boards.greenhouse.io/rocketlab/jobs/8232634003",
     "https://boards-api.greenhouse.io/v1/boards/rocketlab/jobs/8232634003"),
])
def test_job_pages_use_the_json_api(monkeypatch, url, api):
    from jobbot import pages
    asked = []

    async def fake_get_json(session, u, **kwargs):
        asked.append(u)
        return {"jobPostingInfo": {"jobDescription": "<p>US citizenship required</p>"},
                "content": "&lt;p&gt;US citizenship required&lt;/p&gt;"}

    monkeypatch.setattr(pages, "get_json", fake_get_json)
    assert asyncio.run(pages.fetch_page_text(None, url)) == "US citizenship required"
    assert asked == [api]


# ------------------------------------------------------------------ Discord connection drops

class FlakySession:
    """Stands in for aiohttp: the first `drops` posts lose the connection, then Discord answers."""

    def __init__(self, drops):
        self.drops, self.calls = drops, 0

    def post(self, url, **kwargs):
        import aiohttp
        self.calls += 1
        if self.calls <= self.drops:
            raise aiohttp.ClientConnectionError("Connection reset by peer")
        return FakeResponse()


class FakeResponse:
    status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.mark.parametrize("drops, sent, calls", [(2, True, 3), (99, False, 5)])
def test_dropped_connection_is_retried_not_a_crash(monkeypatch, drops, sent, calls):
    from jobbot.discord_post import Poster

    async def no_wait(seconds):
        pass

    monkeypatch.setattr("jobbot.discord_post.asyncio.sleep", no_wait)
    session = FlakySession(drops)
    poster = Poster(session, {"internship": {"webhook": "https://discord.test/hook"}})
    intern = job("Software Engineer Intern")
    intern.category, intern.country = "internship", "CA"
    assert asyncio.run(poster.post_job(intern, None)) is sent
    assert session.calls == calls


# ------------------------------------------------------------------ Workday blocking

def test_maintenance_page_pauses_instead_of_failing(monkeypatch):
    """Workday redirects to community.workday.com/maintenance-page during planned downtime."""
    from jobbot import models
    from jobbot.models import RateLimited, get_json

    class Resp:
        status, url = 200, "https://community.workday.com/maintenance-page"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class Session:
        def request(self, *args, **kwargs):
            return Resp()

    with pytest.raises(RateLimited, match="maintenance"):
        asyncio.run(get_json(Session(), "https://rbc.wd3.myworkdayjobs.com/wday/cxs/rbc/X/jobs"))


def test_old_failures_clear_once_a_source_is_only_rate_limited():
    # Sources that failed before the 429 fix kept "failing" forever while they were only
    # rate limited after it, which is where the summary's 38 came from.
    store = Store(":memory:")
    for _ in range(5):
        store.source_failed("workday:RBC:RBCGLOBAL1", "HTTP 429")
    assert store.health()["failing"] == 1
    store.source_limited("workday:RBC:RBCGLOBAL1", "HTTP 429")
    h = store.health()
    assert (h["failing"], h["limited"]) == (0, 1)
    store.source_ok("workday:RBC:RBCGLOBAL1", 3)
    assert store.health()["limited"] == 0


def test_summary_mentions_paused_sources():
    text = summary_text({"posted_today": 9, "sources": 254, "failing": 0, "limited": 38, "failing_names": []})
    assert "38 paused by rate limits or maintenance" in text


# ------------------------------------------------------------------ day 2: more lists, link keys

def test_job_ids_in_the_query_keep_jobs_apart():
    # Waymo, IBM and Greenhouse custom domains put the job id after "?"; dropping the whole
    # query string made all of a company's jobs look like one.
    a = job("Software Engineer Intern", url="https://careers.withwaymo.com/jobs?gh_jid=111&utm_source=Simplify")
    b = job("Hardware Intern", url="https://careers.withwaymo.com/jobs?gh_jid=222", job_id="2")
    assert a.url_key != b.url_key
    # Tracking parameters and /application still don't matter.
    c = job("Intern", url="https://job-boards.greenhouse.io/rescale/jobs/9/application?embed=true&ref=Simplify")
    d = job("Intern", url="https://boards.greenhouse.io/rescale/jobs/9", job_id="3")
    assert c.url_key == d.url_key


def test_short_links_are_resolved_before_checking(monkeypatch):
    async def fake_resolve(session, url):
        return "https://careers.se.com/jobs/152107?lang=en-us"

    monkeypatch.setattr("jobbot.app.resolve_url", fake_resolve)
    j = job("Security Analyst Intern", ["Victoria, Canada"], url="https://go.vansh.nyc/1YU", category="internship")
    j.extra["short_url"] = True
    assert asyncio.run(make_bot().evaluate(None, {}, CommunityList([]), j))[0]
    assert j.url == "https://careers.se.com/jobs/152107?lang=en-us"


def test_mba_internships_are_dropped():
    assert not FILTERS.classify(job("MBA Internship - Global Pricing & Product Reporting Analytics",
                                    ["NYC"], category="internship"))
