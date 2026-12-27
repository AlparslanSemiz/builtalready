"""Which warnings a candidate gets, and what they mean for it."""

from datetime import date
from typing import Any

import pytest

from builtalready.core import quality
from builtalready.core.selection.use_order import is_little_used
from builtalready.core.texts import readme_text
from tests.factories import candidate

TODAY = date(2026, 12, 16)
GOOD = {"stars": 500, "last_push": "2026-11-01", "license": "MIT"}


@pytest.mark.parametrize(
    ("fields", "note", "neglected"),
    [
        ({"archived": True}, "archived", True),
        ({"last_push": "2024-12-15"}, "no update for 2 years", True),
        ({"license": "none"}, "no license detected", False),
        ({"license": "NOASSERTION"}, "unclear license", False),
        ({"stars": 19}, "no sign of use", True),
        ({"package_status": "retired"}, "the latest version is retired", False),
        ({"package_status": "discontinued"}, "the package is discontinued", False),
        ({"package_status": "withdrawn"}, "its authors deprecated the package", True),
    ],
)
def test_each_sign_gives_its_own_warning(fields, note, neglected):
    tool = candidate(**GOOD | fields)
    assert quality.quality_notes(tool, TODAY) == [note]
    assert quality.is_neglected(tool, TODAY) is neglected


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"last_push": "2024-12-17"},
        {"last_push": "2020-01-01", "last_release": "2026-01-01"},
        {"stars": 20},
        {"stars": "?"},
        {"stars": 3, "dependents": 1},
        {"stars": 3, "total_downloads": 5_000_000},
        {"license": "?"},
    ],
    ids=["good", "not yet two years", "a release counts", "20 stars", "stars unknown",
         "few stars but used", "a crate",
         "license unknown"],
)  # fmt: skip
def test_unknown_or_sufficient_measures_give_no_warning(fields):
    assert quality.quality_notes(candidate(**GOOD | fields), TODAY) == []


@pytest.mark.parametrize(
    "sign",
    [
        {"awesome": 1},
        {"listed_in": 2},
        {"brew_installs": 5},
        {"packaged_in": "brew"},
        {"recipes": ["debian"]},
        {"packages": [{"manager": "brew", "name": "x", "confirmed_by": "homebrew"}]},
    ],
    ids=lambda sign: next(iter(sign)),
)
def test_a_tool_that_somebody_else_names_is_not_without_a_sign_of_use(sign):
    """The row would say "2 lists" and "no sign of use" at once."""
    tool = candidate(**GOOD | {"stars": 3} | sign)
    assert quality.quality_notes(tool, TODAY) == [] and not is_little_used(tool)


def test_where_a_tool_lives_is_a_fact_and_no_warning():
    """`!` marks warnings only; a renamed tool in good health has none. The comma inside the
    parentheses separates nothing."""
    facts = [
        "brew formula: 848 installs/30 days",
        "unofficial mirror",
        "lives at https://codeberg.org/o/r (its GitHub homepage, not checked)",
        "moved: o/new",
    ]
    notes = ", ".join(["archived", facts[0], "need texts: awesome, debian", *facts[1:]])
    tool = candidate(quality_notes=notes, recipes=["awesome", "debian"])
    assert quality.split_notes(tool) == (
        [*facts, "also described by awesome, debian"],
        ["archived"],
    )


def test_an_unconfirmed_package_is_no_sign_of_use():
    package = {"manager": "npm", "name": "x", "confirmed_by": None}
    tool = candidate(**GOOD | {"stars": 3, "packages": [package], "listed_in": 0, "recipes": []})
    assert quality.quality_notes(tool, TODAY) == ["no sign of use"] and is_little_used(tool)


def test_use_that_could_not_be_read_is_not_called_no_use():
    unread = candidate(**GOOD | {"stars": 3, "usage_unread": True})
    assert quality.quality_notes(unread, TODAY) == [] and not is_little_used(unread)
    known = unread | {"dependents": 0}  # another source gave the count
    assert quality.quality_notes(known, TODAY) == ["no sign of use"] and is_little_used(known)


@pytest.mark.parametrize(
    ("measure", "least"),
    [("stars", 1000), ("monthly_downloads", 20_000), ("dependents", 100), ("awesome", 3)],
)
def test_a_tool_is_established_from_its_limit_on(measure, least):
    tool = GOOD | {"stars": 50}
    assert quality.is_established(candidate(**tool | {measure: least}), TODAY)
    assert not quality.is_established(candidate(**tool | {measure: least - 1}), TODAY)


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        ("Licensed under the GNU GPL.", "GNU GPL"),
        ("## License\n\nThe MIT License (MIT)", "MIT"),
        ("released under the Apache License, Version 2.0", "Apache License, Version 2.0"),
        ("Checks that files have an MIT license header", ""),
    ],
)
def test_a_license_that_only_the_readme_names_is_said(readme, expected):
    said = readme_text.stated_license(readme)
    row: Any = {"license": "none", "stars": 900, "readme_license": said}
    note = f"no license file (the README says {expected})" if expected else "no license detected"
    assert said == expected and quality.quality_notes(row, date(2026, 12, 26)) == [note]


NPM = {"manager": "npm", "name": "a", "confirmed_by": "manifest"}


def test_a_starred_shell_without_a_release_gets_a_warning():
    today = date(2026, 12, 26)
    row = candidate("o/a", stars=100, created="2026-11-10", last_push="2026-12-20")
    note = "new and starred but without a release or package: look closely"
    assert note in quality.quality_notes(row, today)
    assert note not in quality.quality_notes({**row, "last_release": "2026-12-01"}, today)
    assert note not in quality.quality_notes({**row, "created": "2026-01-10"}, today)
    assert note not in quality.quality_notes({**row, "listed_in": 2}, today)
    assert note not in quality.quality_notes({**row, "packages": [NPM]}, today)
    # an outage of the registry is no missing package
    assert note not in quality.quality_notes({**row, "usage_unread": True}, today)


def test_downloads_alone_are_no_sign_of_use():
    row = candidate("o/a", stars=1, monthly_downloads=194_108, dependents=0)
    note = "many downloads but no dependents and hardly a star"
    assert note in quality.quality_notes(row, date(2026, 12, 26))
    assert note not in quality.quality_notes({**row, "dependents": 3}, date(2026, 12, 26))
