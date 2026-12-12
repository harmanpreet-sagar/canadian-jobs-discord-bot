"""The /jobbot lookup: saved posts can be filtered by country, role and age, and the
reply fits Discord's size limits."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from jobbot.models import Job
from jobbot.store import Store

discord = pytest.importorskip("discord")
from jobbot.commands import MAX_EMBED_TEXT, MAX_JOBS, format_jobs  # noqa: E402


def make_job(n, country="CA", category="internship", days_old=0.5):
    job = Job(source="test", company=f"Company {n}", job_id=str(n), title=f"Software Intern {n}",
              url=f"https://example.com/{n}", locations=["Toronto, ON, Canada"],
              posted_at=datetime.now(timezone.utc) - timedelta(days=days_old))
    job.country, job.category = country, category
    return job


def test_recent_posts_filters():
    store = Store(":memory:")
    store.save_match(make_job(1), None)
    store.save_match(make_job(2, country="US"), "unknown")
    store.save_match(make_job(3, category="newgrad"), None)
    store.save_match(make_job(4, days_old=5), None)

    assert len(store.recent_posts(3)) == 3
    assert len(store.recent_posts(7)) == 4
    assert [j["company"] for j in store.recent_posts(3, country="CA", category="internship")] == ["Company 1"]
    assert [j["company"] for j in store.recent_posts(3, country="US")] == ["Company 2"]


def test_newest_first_and_old_rows_pruned():
    store = Store(":memory:")
    store.save_match(make_job(1, days_old=2), None)
    store.save_match(make_job(2, days_old=1), None)
    store.save_match(make_job(3, days_old=90), None)   # pruned on save
    assert [j["company"] for j in store.recent_posts(30)] == ["Company 2", "Company 1"]


def test_reply_fits_discord_limits():
    store = Store(":memory:")
    for n in range(120):
        store.save_match(make_job(n), None)
    embeds = format_jobs(store.recent_posts(3), "Internships · Canada · last 3 days")
    assert all(len(e.description) <= MAX_EMBED_TEXT for e in embeds)
    assert sum(e.description.count("**Company") for e in embeds) == MAX_JOBS
    assert "120" in embeds[-1].footer.text


def test_empty_reply():
    [embed] = format_jobs([], "Internships · Canada · last 3 days")
    assert "No matching jobs" in embed.description
