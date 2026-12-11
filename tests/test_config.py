"""Checks config.yaml and companies.yaml, so a typo fails the tests instead of silently
breaking a source when the bot runs."""

from pathlib import Path

import pytest
import yaml

from jobbot.app import source_key
from jobbot.sources import load_sources

ROOT = Path(__file__).resolve().parent.parent
CONFIG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
COMPANIES = yaml.safe_load((ROOT / "companies.yaml").read_text(encoding="utf-8"))

# Fields each platform needs in companies.yaml (Big Tech sites need none).
REQUIRED = {
    "greenhouse": ["slug"], "lever": ["slug"], "ashby": ["slug"], "smartrecruiters": ["slug"],
    "workday": ["tenant", "host", "site"], "github": ["url", "category"], "frogg": ["url", "category"],
    "icims": ["host"],
}


@pytest.mark.parametrize("entry", COMPANIES, ids=lambda e: f"{e.get('platform')}:{e.get('name')}")
def test_company_entry_is_valid(entry):
    assert entry.get("name"), "every entry needs a name"
    assert entry.get("platform") in load_sources(), f"unknown platform {entry.get('platform')!r}"
    for field in REQUIRED.get(entry["platform"], []):
        assert entry.get(field), f"{entry['platform']} entries need `{field}`"
    if "category" in entry:
        assert entry["category"] in ("internship", "newgrad")
    if entry["platform"] == "workday":
        assert str(entry["host"]).startswith("wd"), "host looks like wd1, wd3, wd5..."
    if entry["platform"] == "icims":
        assert "/" not in entry["host"], "host is just the domain, e.g. careers-acme.icims.com"


def test_no_duplicate_sources():
    keys = [source_key(e) for e in COMPANIES]
    duplicates = {k for k in keys if keys.count(k) > 1}
    assert not duplicates, f"listed twice in companies.yaml: {sorted(duplicates)}"


def test_config_values():
    assert set(CONFIG.get("countries", [])) <= {"CA", "US", "UK"}
    assert CONFIG.get("us_sponsorship", "drop_no") in ("drop_no", "off")
    for channel in ("internship", "newgrad"):
        role = (CONFIG.get("channels", {}).get(channel) or {}).get("role_id", "")
        # Unquoted role IDs become numbers in YAML and can lose precision.
        assert role in ("", None) or (isinstance(role, str) and role.isdigit()), \
            f"channels.{channel}.role_id should be a quoted number, e.g. \"1234567890\""
    for platform, minutes in (CONFIG.get("intervals") or {}).items():
        assert minutes >= 5, f"intervals.{platform} below 5 minutes would hammer the job sites"
