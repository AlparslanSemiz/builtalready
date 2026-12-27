"""Where to start: one tool, its command, why, and what to check."""

import pytest

from builtalready.core.view import brief, json_view, tool_view
from tests import factories


def _row(name="o/a", **fields):
    package = {"manager": "npm", "name": "a", "confirmed_by": "manifest"}
    return factories.candidate(name, **({"match": "yes", "packages": [package]} | fields))


def _result(*rows, **fields):
    return factories.result(*rows, **fields)


def test_a_quick_search_starts_with_the_first_tool_that_does_the_job():
    data = _result(_row(quality_notes="unclear license"), _row("o/b"), _row("o/c", match="part"))
    start = brief.start(data)
    assert start is not None
    assert (start["name"], start.get("install")) == ("o/a", "npm install a")
    assert start["check"] == ["unclear license"] and start["otherwise"] == ["o/b"]
    assert json_view.build(data)["start_here"]["name"] == "o/a"


def test_nothing_to_start_with_if_none_does_the_job():
    assert brief.start(_result(_row(match="part"))) is None
    assert brief.start(_result(_row(archived=True))) is None
    assert brief.lines(_result(factories.candidate("o/a"))) == []


@pytest.mark.parametrize(
    ("package", "expected"),
    [
        ({"confirmed_by": None}, ("", brief.NO_PACKAGE)),
        ({"one_of_several": True}, ("", brief.SEVERAL)),
        ({"outdated": "2019-01-01"}, ("", "")),
        ({"manager": "cargo"}, ("", "")),
        ({"name": "a; rm -rf x"}, ("", "")),
        ({"name": "--index-url=x"}, ("", "")),
        ({"manager": "brew --cask"}, ("brew install --cask a", "")),
    ],
)
def test_a_command_only_for_a_proven_package_with_a_plain_name(package, expected):
    whole = {"manager": "npm", "name": "a", "confirmed_by": "manifest"} | package
    assert brief.install(_row(packages=[whole])) == expected


def test_a_well_known_tool_that_the_need_names_may_do_it_itself():
    known = factories.candidate("vercel/next.js", stars=130_000, match="part")
    data = _result(_row(), known, query="sitemap for my Next.js site")
    assert "vercel/next.js" in brief.named_in_need(data)
    assert not brief.named_in_need(_result(_row(), known, query="sitemap for my site"))


def test_one_checked_tool_shows_each_condition_with_its_quote():
    row = _row(
        evidence=[
            {
                "condition": "not: requires Redis",
                "kind": "must_not",
                "state": "met",
                "quote": "a built-in memory store",
                "source": "readme",
            }
        ]
    )
    details = {
        "candidate": "o/a",
        "proven": ["not: requires Redis"],
        "violated": ["works offline"],
        "unknown": ["is fast"],
        "exclusions_unknown": [],
    }
    text = tool_view.view(_result(row, judge={"verdict": "verify", "details": details}))
    assert '- met: must not: requires Redis: "a built-in memory store" (readme)' in text
    assert "- BROKEN: works offline" in text and "- not said: is fast" in text
    assert "install:   npm install a" in text and text.endswith(tool_view.ONE_ONLY)
