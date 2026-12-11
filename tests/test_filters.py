"""Tests for jobbot/filters.py: location, level, term, role and sponsorship decisions.

Run with:  .venv/Scripts/python -m pytest tests/test_filters.py -q

Most cases are hand-written tricky inputs. The "real" cases were sampled from the
SimplifyJobs New-Grad / Summer-Internship lists. If those JSON files are available
(set SIMPLIFY_DIR), test_simplify_location_agreement also checks the whole dataset.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobbot.filters import (  # noqa: E402
    Filters, job_country, job_level, job_term, location_country, sponsorship_status, uk_restricted,
)
from jobbot.models import Job  # noqa: E402


def make_job(title="Software Engineer Intern", locations=None, description=None,
             sponsorship=None, url="https://example.com/jobs/1", extra=None) -> Job:
    return Job(source="test", company="Acme", job_id="1", title=title, url=url,
               locations=locations or [], description=description,
               sponsorship=sponsorship, extra=extra or {})


FILTERS = Filters({})


# ------------------------------------------------------------------ location

@pytest.mark.parametrize("loc, expected", [
    # Name collisions: the most general (rightmost) part decides.
    ("Vancouver, WA", "US"),
    ("Vancouver, BC", "CA"),
    ("London, ON", "CA"),
    ("London, UK", "UK"),
    ("London", "UK"),
    ("Cambridge, England", "UK"),
    ("New England", None),
    ("London, ON, Canada", "CA"),
    ("Ontario, CA", "US"),                      # Ontario, California
    ("Ontario, OH", "US"),
    ("Toronto, Ontario, CA", "CA"),             # Workday style: CA = country code here
    ("Toronto, ON, CA", "CA"),
    ("Mississauga, CA", "CA"),
    ("San Jose, CA", "US"),
    ("Riverside-San Bernardino-Ontario, CA, CA", "US"),
    ("New Brunswick, NJ", "US"),
    ("Canadian County, OK", "US"),
    ("Cambridge, ON", "CA"),
    ("Cambridge, MA", "US"),
    ("Waterloo, Ontario", "CA"),
    ("Waterloo, IA", "US"),
    ("Washington, DC", "US"),
    ("Washington", "US"),
    ("Denmark, WI", "US"),
    ("Turkey, TX", "US"),
    ("North Wales, PA", "US"),
    ("Portland, OR", "US"),
    ("Irvine, UK", "UK"),
    ("Virginia Water, UK", "UK"),
    ("Dublin, Ireland", None),
    # Remote / hybrid wording
    ("Remote", None),
    ("Remote - Canada", "CA"),
    ("Remote in Canada", "CA"),
    ("Remote in USA", "US"),
    ("Remote - US", "US"),
    ("Remote, can be anywhere", None),          # "can" is not Canada
    ("Hybrid - Toronto", "CA"),
    ("Toronto (Hybrid)", "CA"),
    ("Remote - North America", "US"),
    ("Remote in South Georgia and the South Sandwich Islands", None),
    ("South America", None),
    # Accents, codes, postal codes and other formats
    ("Montréal, QC", "CA"),
    ("Québec, QC", "CA"),
    ("Vancouver, BC, CAN", "CA"),
    ("Toronto, ON M5V 2T6", "CA"),
    ("Seattle, WA 98101", "US"),
    ("US-WA-Seattle", "US"),
    ("CAN-ON-Toronto", "CA"),
    ("USA - Vancouver", "US"),
    ("Seattle, WA, United States", "US"),
    ("NYC", "US"),
    ("New York, NY", "US"),
    ("Maui, Hawaii", "US"),
    ("Remote in Georgia", "US"),
    ("Albuquerque, New Mexico", "US"),
    ("Mexico City, Mexico", None),
    # ISO country codes that look like US state codes
    ("Berlin, DE", None),
    ("Bengaluru, IN", None),
    ("Indianapolis, IN", "US"),
    ("Wilmington, DE", "US"),
    # Several places in one string: Canada wins, like job_country
    ("Toronto, ON / Seattle, WA", "CA"),
    ("New York, NY or Toronto, ON", "CA"),
    ("Paris, France; Austin, TX", "US"),
    ("", None),
])
def test_location_country(loc, expected):
    assert location_country(loc) == expected


# Sampled from the Simplify lists (labels as they appear there).
@pytest.mark.parametrize("loc, expected", [
    ("Toronto, ON, Canada", "CA"), ("Seattle, WA", "US"), ("Remote in USA", "US"),
    ("Hillsboro, OR", "US"), ("Canada", "CA"), ("Bristol, UK", "UK"),
    ("McKeesport, PA", "US"), ("Long Island, New York", "US"), ("Manhattan, NYC", "US"),
    ("Ottawa, ON, Canada", "CA"), ("Bangalore, India", None), ("Singapore", None),
    ("Remote in Puerto Rico", "US"), ("Montreal, QC, Canada", "CA"), ("Florida", "US"),
])
def test_location_country_simplify_samples(loc, expected):
    assert location_country(loc) == expected


def test_job_country_prefers_canada():
    assert job_country(make_job(locations=["Seattle, WA", "Toronto, ON"])) == "CA"
    assert job_country(make_job(locations=["Seattle, WA", "London, UK"])) == "US"
    assert job_country(make_job(locations=["London, UK"])) == "UK"
    assert job_country(make_job(locations=["London, UK", "Toronto, ON"])) == "CA"
    assert job_country(make_job(locations=[])) is None


SIMPLIFY_DIR = Path(os.environ.get(
    "SIMPLIFY_DIR", r"C:/Users/harma/AppData/Local/Temp/claude/s/175452031601/scratchpad"))
US_CODES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT "
               "NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR".split())


def _simplify_truth(loc: str) -> str | None:
    """Ground truth from Simplify's tidy labels: 'City, ST', '..., Canada', 'Remote in USA'."""
    if re.search(r"\b(Canada|CAN)\b", loc):
        return "CA"
    if re.search(r"\b(USA|US|U\.S\.|United States|NYC|Puerto Rico)\b", loc):
        return "US"
    if re.search(r"\b(UK|United Kingdom|England|Scotland|Wales|London)\b", loc):
        return "UK"
    from jobbot.filters import US_STATES
    if loc.strip().lower() in US_STATES or loc.strip() in US_CODES:
        return "US"
    m = re.search(r",\s*([A-Z]{2})$", loc.strip())
    if m and m.group(1) in US_CODES:
        return "US"
    if re.fullmatch(r"(Long Island, New York|Remote in (Georgia|Washington)|Maui, Hawaii)", loc):
        return "US"
    return None


@pytest.mark.skipif(not (SIMPLIFY_DIR / "New-Grad-Positions.json").exists(),
                    reason="Simplify data not downloaded")
def test_simplify_location_agreement():
    total = agree = 0
    for name in ("New-Grad-Positions.json", "Summer2026-Internships.json"):
        path = SIMPLIFY_DIR / name
        if not path.exists():
            continue
        for rec in json.loads(path.read_text(encoding="utf-8")):
            for loc in rec.get("locations") or []:
                total += 1
                agree += location_country(loc) == _simplify_truth(loc)
    assert total > 1000
    assert agree / total >= 0.99


def test_classify_keeps_uk_when_enabled():
    uk = Filters({"countries": ["CA", "US", "UK"]})
    job = make_job("Software Engineer Intern", ["London, England, United Kingdom"])
    assert uk.classify(job) and job.country == "UK"


@pytest.mark.parametrize("text, expected", [
    ("Applicants must have the right to work in the UK.", False),   # Youth Mobility visa covers it
    ("We are unable to offer visa sponsorship.", False),
    ("This role requires SC clearance.", True),
    ("Applicants must be a British citizen.", True),
    ("UK nationals only due to the nature of the work.", True),
])
def test_uk_restricted(text, expected):
    job = make_job("Software Engineer Intern", ["London, UK"])
    job.description = text
    assert uk_restricted(job) == expected


# ------------------------------------------------------------------ level

@pytest.mark.parametrize("title, expected", [
    # Internships / co-ops
    ("Co-op Software Developer (Winter 2027)", "internship"),
    ("Stagiaire en développement logiciel", "internship"),
    ("Data Scientist Intern - PhD", "internship"),
    ("Summer Analyst - Technology", "internship"),
    ("Product Manager Intern", "internship"),           # "manager" before "intern" is fine
    ("Program Manager Intern", "internship"),
    ("Associate Product Manager Intern", "internship"),
    ("Student Researcher", "internship"),
    ("Software Engineer Intern/Co-op", "internship"),
    ("Weapon Systems Algorithms Engineer - Summer Placement 2027", "internship"),
    ("PEY Co-op - Software", "internship"),
    ("Accounting Intern", "internship"),                # level only; role filter rejects it
    # People who run intern programmes are not interns
    ("Internship Program Manager", None),
    ("Co-op Coordinator", None),
    ("University Recruiter", None),
    ("Manager, Internship Programs", None),
    ("Internal Audit Analyst", None),
    ("International Trade Specialist", None),
    # New grad
    ("SWE New Grad 2027", "newgrad"),
    ("Software Engineer I", "newgrad"),
    ("Software Engineer 1 - Full-Stack", "newgrad"),
    ("Engineer 1", "newgrad"),
    ("Associate Product Manager", "newgrad"),
    ("Associate Software Engineer", "newgrad"),
    ("Software Engineer Associate", "newgrad"),
    ("Product Designer, Early Career", "newgrad"),
    ("Forward Deployed Engineer, New Grad", "newgrad"),
    ("Technology Consultant - Campus Hire", "newgrad"),
    ("Junior Data Scientist", "newgrad"),
    ("Early Careers: Software Development Engineer", "newgrad"),
    ("Software Engineer, PhD, University Graduate", "newgrad"),
    ("Engineer 2 New Grad - Software - Autonomy Capabilities", "newgrad"),
    ("Product Manager, New Grad", "newgrad"),
    ("Graduate Product Manager", "newgrad"),
    ("Associate Integration and Test Engineering", "newgrad"),
    ("Informatics Analyst - College Program", "newgrad"),
    # Not entry level
    ("Software Engineer II", None),
    ("Software Engineer III", None),
    ("Data Scientist 2", None),
    ("Senior Software Engineer, New Grad Mentor", None),
    ("Staff Engineer - University Programs", None),
    ("Software Engineer", None),                        # unknown; curated lists can force it
    ("Postdoctoral Researcher, Machine Learning", None),
])
def test_job_level(title, expected):
    assert job_level(title) == expected


@pytest.mark.parametrize("title, expected", [
    ("Co-op Software Developer (Winter 2027)", "Winter 2027"),
    ("Software Engineer Intern - Summer 2027", "Summer 2027"),
    ("2027 Fall Co-op", "Fall 2027"),
    ("Software Engineer Co-op - January 2027 - May 2027", "Winter 2027"),
    ("Software Engineer Intern", None),
])
def test_job_term(title, expected):
    assert job_term(title) == expected


# ------------------------------------------------------------------ role

@pytest.mark.parametrize("title", [
    "Software Engineer Intern", "Data Scientist Intern - PhD", "Associate Product Manager",
    "Product Designer, Early Career", "Forward Deployed Engineer, New Grad",
    "Technology Consultant - Campus Hire", "Summer Analyst - Technology",
    "Marketing Data Analyst Intern",          # judgement call: data role wins over marketing
    "Business Analyst Intern", "Project Manager Co-op", "Technical Program Manager Intern",
    "UX Designer Intern", "UI/UX Design Co-op", "Stagiaire en développement logiciel",
    "Machine Learning Engineer Intern", "FPGA Engineer 1", "Design Verification Intern",
    "DFT Intern", "GPU Intern", "Quantitative Research Intern", "IT Support Co-op",
    "Security Engineer Intern", "Pharmacy Intern - Data Analytics", "Sales Engineer Intern",
    "Offering Management Intern", "Electrical Engineer Intern", "Systems Engineer Intern",
    "Cloud Infrastructure Co-op", "Product Management Intern", "Business Systems Analyst",
])
def test_role_accepts(title):
    assert FILTERS.role_ok(title)


@pytest.mark.parametrize("title", [
    "Accounting Intern", "Sales Development Representative Intern", "Internal Audit Analyst",
    "International Trade Specialist", "Marketing Intern", "Human Resources Co-op",
    "HR Intern", "Legal Intern", "Nursing Co-op", "Registered Nurse - New Grad",
    "Tax Intern", "Recruiting Coordinator Intern", "Technical Recruiter Intern",
    "Civil Engineering Intern", "Retail Store Associate", "Security Guard",
    "Financial Analyst Intern", "Customer Service Representative", "Electronics Technician",
    "Investment Banking Summer Analyst", "Communications Intern", "Graphic Designer Intern",
])
def test_role_rejects(title):
    assert not FILTERS.role_ok(title)


def test_config_keywords_extend_lists():
    f = Filters({"filters": {"extra_role_keywords": ["actuarial"],
                             "exclude_title_keywords": ["clearance"]}})
    assert f.role_ok("Actuarial Intern")
    assert not f.role_ok("Software Engineer Intern - Clearance Required")


# ------------------------------------------------------------------ classify()

def test_classify_fills_fields():
    job = make_job("Software Engineer Intern - Summer 2027", ["Toronto, ON, Canada"])
    assert FILTERS.classify(job)
    assert (job.country, job.category, job.term) == ("CA", "internship", "Summer 2027")


def test_classify_rejects_foreign_and_non_tech():
    assert not FILTERS.classify(make_job("Software Engineer Intern", ["London, UK"]))   # UK not in countries
    assert not FILTERS.classify(make_job("Software Engineer Intern", ["Paris, France"]))
    assert not FILTERS.classify(make_job("Accounting Intern", ["Toronto, ON"]))
    assert not FILTERS.classify(make_job("Software Engineer II", ["Seattle, WA"]))


def test_classify_forced_category_but_not_senior():
    forced = {"forced_category": "newgrad"}
    job = make_job("Software Engineer", ["Seattle, WA"], extra=forced)
    assert FILTERS.classify(job) and job.category == "newgrad"
    assert not FILTERS.classify(make_job("Senior Software Engineer", ["Seattle, WA"], extra=forced))
    assert not FILTERS.classify(make_job("Software Engineer III", ["Seattle, WA"], extra=forced))
    assert not FILTERS.classify(make_job("Internship Program Manager", ["Seattle, WA"], extra=forced))


# ------------------------------------------------------------------ sponsorship

@pytest.mark.parametrize("description, expected", [
    ("We are unable to sponsor visas for this role.", "no"),
    ("The company will not sponsor.", "no"),
    ("We do not offer visa sponsorship.", "no"),
    ("Candidates must not now or in the future require sponsorship for employment visa status.", "no"),
    ("Must be authorized to work in the US without requiring sponsorship.", "no"),
    ("No visa sponsorship is available for this position.", "no"),
    ("U.S. citizenship is required.", "no"),
    ("Applicants must be a U.S. citizen.", "no"),
    ("Must be a US person as defined by ITAR.", "no"),
    ("Active Secret security clearance required.", "no"),
    ("Ability to obtain a DoD security clearance.", "no"),
    ("TS/SCI with polygraph preferred.", "no"),
    ("Visa sponsorship is available for this role.", "yes"),
    ("We sponsor H-1B visas.", "yes"),
    ("We are happy to sponsor visas for strong candidates.", "yes"),
    ("Great team, free lunch, competitive pay.", "unknown"),
    (None, "unknown"),
])
def test_sponsorship_from_description(description, expected):
    assert sponsorship_status(make_job(description=description)) == expected


@pytest.mark.parametrize("title, url", [
    ("Software Engineer Intern - Cleared", "https://example.com/1"),
    ("Software Engineer - TS/SCI", "https://example.com/1"),
    ("Software Engineer Intern (Top Secret)", "https://example.com/1"),
    ("Software Engineer New Grad - Secret Clearance Required", "https://example.com/1"),
    ("Software Engineer Intern - US Citizen", "https://example.com/1"),
    ("Embedded Engineer Co-op - U.S. Person Required", "https://example.com/1"),
    # Seen live: the only clue is in the URL slug
    ("Forward Deployed Engineer – Software Engineer Early Career",
     "https://www.amazon.jobs/en/jobs/3001234/forward-deployed-engineer-software-engineer-early-career-us-gov-cleared-2027"),
    ("Software Engineer Intern", "https://jobs.example.com/software_engineer_intern_ts_sci_clearance"),
])
def test_sponsorship_from_title_or_url(title, url):
    # Title/URL signals win even when the source claims sponsorship is offered.
    assert sponsorship_status(make_job(title=title, url=url)) == "no"
    assert sponsorship_status(make_job(title=title, url=url, sponsorship="yes")) == "no"


def test_sponsorship_source_value_and_no_false_positive():
    assert sponsorship_status(make_job(sponsorship="yes")) == "yes"
    assert sponsorship_status(make_job(sponsorship="no", description="We sponsor visas")) == "no"
    # Words that merely contain the signals ("uncleared", "secretary", "focus") must not trip them.
    job = make_job(title="Security Engineer Intern",
                   url="https://example.com/jobs/uncleared-secretary-focus-intern")
    assert sponsorship_status(job) == "unknown"


# ------------------------------------------------------------------ speed

def test_speed_50k_titles():
    """The bot classifies ~50k titles per cycle; keep it well under a few seconds."""
    titles = ["Senior Software Engineer, Platform Infrastructure - Remote",
              "Software Engineer Intern - Summer 2027", "Marketing Coordinator",
              "Associate Product Manager, New Grad", "Data Scientist II"] * 10_000
    start = time.perf_counter()
    for t in titles:
        job_level(t)
        FILTERS.role_ok(t)
    assert time.perf_counter() - start < 5
