"""Tests for the duplicate memory in jobbot/store.py."""

from jobbot.models import Job
from jobbot.store import Store


def make_job(source, job_id, url, locations):
    return Job(source=source, company="Royal Bank of Canada", job_id=job_id,
               title="Wealth Management Technology/Developer Intern", url=url, locations=locations)


def test_new_jobs_are_unseen_until_marked():
    store = Store(":memory:")
    job = make_job("github", "1", "https://example.com/job/1", ["Toronto, ON, Canada"])
    assert store.unseen([job.key]) == {job.key}
    store.mark([job], posted=False)
    assert store.unseen([job.key]) == set()


def test_same_job_from_two_sources_is_caught_by_title_and_location():
    store = Store(":memory:")
    store.mark([make_job("github", "1", "https://a.com/1", ["Toronto, ON, Canada"])], posted=True)
    other = make_job("frogg", "x", "https://b.com/2", ["Toronto, ON, Canada"])
    assert store.already_posted(other)


def test_same_job_from_two_sources_is_caught_by_apply_link():
    store = Store(":memory:")
    url = "https://rbc.wd3.myworkdayjobs.com/en-US/Students/job/Toronto/Dev-Intern_R-1"
    store.mark([make_job("github", "1", url, ["Toronto, ON, Canada"])], posted=True)
    # Different location text and an /apply suffix, but the same link underneath.
    other = make_job("frogg", "x", url.replace("/en-US", "") + "/apply?src=list", ["Toronto"])
    assert store.already_posted(other)


def test_unposted_jobs_do_not_block_others():
    store = Store(":memory:")
    store.mark([make_job("github", "1", "https://a.com/1", ["Toronto, ON, Canada"])], posted=False)
    assert not store.already_posted(make_job("frogg", "x", "https://a.com/1", ["Toronto, ON, Canada"]))
