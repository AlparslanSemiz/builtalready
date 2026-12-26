"""The release date of a tool: the later of its package and its GitHub release."""

from builtalready.core import releases
from tests import factories


def test_githubs_date_survives_the_merge_of_two_rows():
    """A renamed repository: an older package date that comes later must not lower the result."""
    kept, other = factories.candidate("o/new"), factories.candidate("o/old")
    releases.from_github(other, "2026-05-01T00:00:00Z")
    releases.merge(kept, other)
    releases.from_package(kept, "2026-01-01")
    assert kept["last_release"] == "2026-05-01"
