"""The license warning of a search without a verdict."""

import pytest

from builtalready.core import quality
from builtalready.core.judgment import license_notes
from builtalready.core.need import defaults, spec_rules
from tests import factories


def _noted(license_, **fields):
    row = factories.candidate(license=license_, quality_notes="archived", match="yes")
    result = factories.result(row, **fields)
    license_notes.add(result)
    return "contradicts" in str(row.get("quality_notes")), row


def _spec(**conditions):
    return spec_rules.from_input(conditions)


@pytest.mark.parametrize(
    ("license_", "conditions", "warned"),
    [
        ("AGPL-3.0", {"must": ["MIT or Apache license"]}, True),
        ("AGPL-3.0", {"must_not": ["GPL"]}, True),
        ("MIT", {"must_not": ["GPL"]}, False),
        ("MIT", {"must": ["licensed under MIT or Apache"]}, False),
        ("NOASSERTION", {"must": ["MIT license"]}, False),  # not known is not contradicted
        ("?", {"must": ["MIT license"]}, False),
        ("GPL-3.0", {"must": ["detects MIT dependencies"]}, False),  # not about its own license
    ],
)
def test_only_a_known_license_that_contradicts_is_marked(license_, conditions, warned):
    assert _noted(license_, spec=_spec(**conditions))[0] is warned


def test_the_license_rules_of_a_configuration_file_count_without_a_spec():
    view = defaults.view([], {}, {"allow_licenses": ["MIT", "Apache"]}, judged=False)
    marked, row = _noted("GPL-3.0 (package record)", defaults=view)
    assert marked
    warning = "license GPL-3.0 (package record) contradicts your license condition"
    assert quality.split_notes(row) == ([], ["archived", warning])


def test_assumed_conditions_and_a_verdict_add_nothing():
    assumed = _spec(must=["MIT license"])
    assumed["must"][0]["origin"] = "assumed"
    assert not _noted("GPL-3.0", spec=assumed)[0]
    judge = {"verdict": "use"}
    assert not _noted("GPL-3.0", spec=_spec(must=["MIT license"]), judge=judge)[0]
