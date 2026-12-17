"""The registry file: merged with the bundled sources, checked against its schema."""

import pytest

from builtalready.sources import registry
from tests.conftest import stops

OWN = """
[[tools]]
name = "lychee"
url = "https://github.com/Lycheeverse/lychee.git"
status = "in_use"
note = "link checks"

[[tools]]
name = "other"
url = "https://other.example/"
status = "rejected"
note = "needs Java"

[[sources]]
name = "awesome-x"
url = "https://github.com/o/awesome-x"
area = "x"
scanner = "awesome"
"""


@pytest.fixture
def own(tmp_path, monkeypatch):
    path = tmp_path / "registry.toml"
    path.write_text(OWN)
    monkeypatch.setenv(registry.VARIABLE, str(path))
    return path


def test_without_a_file_only_the_bundled_sources_are_known(monkeypatch):
    monkeypatch.delenv(registry.VARIABLE, raising=False)
    data = registry.load()
    assert data["tools"] == data["in_house"] == []
    assert "general" in registry.areas(data["sources"][0])


def test_own_file_adds_tools_and_lists_to_the_bundled_sources(own):
    data = registry.load()
    assert data["sources"][0]["name"] == "github-search" and own.exists()
    assert registry.areas(data["sources"][-1]) == ["x"]
    assert registry.record_state(data) == {
        "lycheeverse/lychee": "in_use",
        "https://other.example": "rejected: needs Java",
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[[tools]]\nname = "a"\nurl = "http://a.example"\nstatus = "used"\nnote = "n"', "status"),
        ("[[tools]\n", "cannot read"),
        ('[[unknown]]\nname = "a"\n', "unknown"),
    ],
)
def test_a_malformed_file_stops_the_run_with_the_reason(own, capsys, text, message):
    own.write_text(text)
    with stops(capsys, message):
        registry.load()
