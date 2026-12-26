"""A wrong record in `hubs.toml` is named, so that a contributor can correct it."""

import pytest

from builtalready.builders import hub_fetch
from builtalready.infra import files


def test_every_indexed_hub_of_the_package_has_the_fields_of_its_form():
    hubs = files.read_toml("hubs.toml")["hub"]
    for hub in hubs:
        if hub["status"] == "indexed":
            hub_fetch.check_record(hub)


@pytest.mark.parametrize(
    ("record", "problem"),
    [
        ({"form": "Awesome"}, "unknown form 'Awesome'"),
        ({"form": "csv", "repo": "o/r"}, r"form 'csv' needs \['file'\]"),
    ],
)
def test_a_wrong_record_is_refused_with_its_name_and_the_reason(record, problem):
    with pytest.raises(ValueError, match=f"o/list: {problem}"):
        hub_fetch.check_record({"name": "o/list", **record})
