"""The registry file: merged with the bundled sources, checked against its schema."""

import os

import pytest

from builtalready.sources import own_registry
from tests.conftest import stops
from tests.platforms import WINDOWS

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
    monkeypatch.setenv(own_registry.VARIABLE, str(path))
    return path


def test_without_a_file_only_the_bundled_sources_are_known(monkeypatch):
    monkeypatch.delenv(own_registry.VARIABLE, raising=False)
    data = own_registry.load()
    assert data["tools"] == data["in_house"] == []
    assert "general" in own_registry.areas(data["sources"][0])


def test_an_address_with_an_anchor_still_names_its_repository():
    assert own_registry.key("https://github.com/O/Tool#readme") == "o/tool"
    assert own_registry.key("https://github.com/o/tool/tree/main/part") != "o/tool"  # a part


def test_own_file_adds_tools_and_lists_to_the_bundled_sources(own):
    data = own_registry.load()
    assert data["sources"][0]["name"] == "github-search" and own.exists()
    assert own_registry.areas(data["sources"][-1]) == ["x"]
    assert own_registry.record_state(data) == {
        "lycheeverse/lychee": "in_use",
        "https://other.example": "rejected: needs Java",
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[[tools]]\nname = "a"\nurl = "http://a.example"\nstatus = "used"\nnote = "n"', "status"),
        ("[[tools]\n", "cannot read"),
        ("tools = " + "[" * 30_000, "cannot read"),
        ('[[unknown]]\nname = "a"\n', "unknown"),
    ],
)
def test_a_malformed_file_stops_the_run_with_the_reason(own, capsys, text, message):
    own.write_text(text)
    with stops(capsys, message):
        own_registry.load()


@pytest.mark.skipif(WINDOWS, reason="no FIFO on Windows")
def test_only_a_regular_file_of_limited_size_is_read(own, capsys, monkeypatch):
    own.unlink()
    os.mkfifo(own)  # opening it would block
    with stops(capsys, "not a regular file"):
        own_registry.load()
    own.unlink()
    own.write_text("#" * 64)
    monkeypatch.setattr(own_registry, "LIMIT", 32)
    with stops(capsys, "larger than"):
        own_registry.load()
