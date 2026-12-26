"""Which warnings a candidate gets, and what they mean for it."""

from datetime import date

import pytest

from builtalready.core import quality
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
        {"license": "?"},
    ],
    ids=["good", "not yet two years", "a release counts", "20 stars", "stars unknown",
         "few stars but used", "license unknown"],
)  # fmt: skip
def test_unknown_or_sufficient_measures_give_no_warning(fields):
    assert quality.quality_notes(candidate(**GOOD | fields), TODAY) == []
