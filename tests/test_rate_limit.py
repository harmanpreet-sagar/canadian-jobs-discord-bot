"""A "too many requests" answer from Workday pauses that whole server cluster, without
counting as a failure."""

import asyncio

import pytest

from jobbot.models import RateLimited
from jobbot.sources import workday


def test_rate_limit_pauses_the_cluster(monkeypatch):
    calls = []

    async def fake_get_json(session, url, **kwargs):
        calls.append(url)
        raise RateLimited(f"HTTP 429 from {url}")

    monkeypatch.setattr(workday, "get_json", fake_get_json)
    monkeypatch.setattr(workday, "_cooldown_until", {})
    a = {"name": "A", "tenant": "a", "host": "wd5", "site": "Careers"}
    b = {"name": "B", "tenant": "b", "host": "wd5", "site": "Careers"}
    other = {"name": "C", "tenant": "c", "host": "wd1", "site": "Careers"}

    with pytest.raises(RateLimited):
        asyncio.run(workday.fetch(None, a))
    assert len(calls) == 1               # stopped after the first 429

    with pytest.raises(RateLimited):     # same cluster: skipped without a request
        asyncio.run(workday.fetch(None, b))
    assert len(calls) == 1

    with pytest.raises(RateLimited):     # a different cluster is still tried
        asyncio.run(workday.fetch(None, other))
    assert len(calls) == 2


def test_wrapped_429_is_not_a_failure():
    # A source that wraps a 429 in its own error must not count toward the failure alert.
    from jobbot.app import JobBot
    from jobbot.store import Store

    bot = JobBot.__new__(JobBot)          # skip __init__: only the store is needed here
    bot.store = Store(":memory:")
    asyncio.run(bot.source_failed("workday:X:site", "Workday search failed for X: HTTP 429 from https://x"))
    failures, limited = bot.store.db.execute("SELECT failures, limited_at FROM sources").fetchone()
    assert failures == 0 and limited is not None     # recorded as paused, not as failing
