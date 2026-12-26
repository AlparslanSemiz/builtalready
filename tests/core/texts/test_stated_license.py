"""The license of a package record is shown as stated: nobody may choose where both hold."""

import pytest

from builtalready.core.judgment import github_facts
from builtalready.core.texts import package_records


@pytest.mark.parametrize(
    ("raw", "shown", "state"),
    [
        ("MIT AND GPL-3.0-only", "MIT AND GPL-3.0-only", "unknown"),
        ("MIT OR GPL-3.0-only", "MIT OR GPL-3.0-only", "met"),
        ("MIT/GPL-3.0-only", "MIT OR GPL-3.0-only", "met"),
        ("MIT, GPL-3.0-only", "MIT, GPL-3.0-only", "unknown"),
    ],
)
def test_the_operator_between_two_licenses_is_kept(raw, shown, state):
    record = {"licenses": raw, "normalized_licenses": ["MIT", "GPL-3.0-only"]}
    assert package_records.stated_license(record) == shown
    assert github_facts.license_state("MIT licensed", "must", shown) == state


def test_a_description_of_badges_only_is_none():
    links = ("https://www.npmjs.com/package/a", None)
    badge = "[![JSR](https://jsr.io/badges/a)](https://jsr.io/a) ![NPM](https://img.shields.io/a"
    row = package_records.package_candidate("a", badge, None, links)
    assert row["description"] == "?"
    row = package_records.package_candidate("a", "Reads [TOML](https://toml.io) files", None, links)
    assert row["description"] == "Reads TOML files"


def test_code_in_typescript_has_types():
    condition = {"kind": "must", "text": "has TypeScript types"}
    assert github_facts.weaker_state(condition, "TypeScript", [], None) == "met"
    assert github_facts.weaker_state(condition, "TypeScript", [], "violated") == "unknown"
    assert github_facts.weaker_state(condition, "JavaScript", [], None) == "unknown"
