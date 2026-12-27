"""The oldest runtime of a project settles conditions that no README mentions."""

import pytest

from builtalready.core.install import runtimes


def test_the_manifests_state_the_runtime():
    files = {
        "pyproject.toml": '[project]\nname = "a"\nrequires-python = ">=3.10"',
        "package.json": '{"engines": {"node": "^18.12 || >=20"}}',
        "Cargo.toml": '[package]\nname = "a"\nrust-version = "1.70"',
    }
    assert runtimes.stated(files) == {"python": ">=3.10", "node": "^18.12 || >=20", "rust": "1.70"}
    assert runtimes.stated({"pyproject.toml": "not toml [", "package.json": "[]"}) == {}


@pytest.mark.parametrize(
    ("text", "kind", "expected"),
    [
        ("needs Python 3.10 or newer", "must_not", "violated"),  # jd/tenacity
        ("requires Python 3.12", "must_not", "met"),
        ("works on Python 3.9", "must", "violated"),
        ("runs on Python 3.11", "must", "met"),
        ("works with Node.js 16", "must", "violated"),
        ("works with Rust 1.80", "must", None),  # the project states none
        ("parses Python 3.9 code", "must", None),
        ("needs a database", "must_not", None),
    ],
)
def test_a_condition_on_a_version(text, kind, expected):
    asked = {"python": ">=3.10", "node": "^18.12 || >=20"}
    assert runtimes.state(text, kind, asked) == expected


def test_an_upper_bound_leaves_a_newer_version_open():
    assert runtimes.state("runs on Python 3.14", "must", {"python": ">=3.9,<3.13"}) is None
