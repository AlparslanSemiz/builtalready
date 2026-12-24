"""The list for a terminal (pure): its layout, what is cut, and what outside text cannot do."""

import json
from pathlib import Path

import pytest

from builtalready.core import packages, terminal
from builtalready.core.parsing import empty_candidate
from builtalready.sources import needs

JUDGED = Path(__file__).parents[1] / "data" / "output" / "deep-judged-all.json"
PLAIN = terminal.Screen(100)


def candidate(name="o/a", **fields):
    return empty_candidate(name, f"https://github.com/{name}") | fields


def result(*candidates, **fields):
    return {
        "query": "retry http requests",
        "registry_matches": [],
        "candidates": list(candidates),
        "sources_checked": ["hn", "npm"],
        "unavailable": {},
        "neighbors": [],
        "model": "",
    } | fields


def test_the_whole_view_of_a_result():
    stamina = candidate(
        "hynek/stamina",
        description="Production-grade retries",
        stars=1482,
        license="MIT",
        last_push="2026-12-14",
        last_release="2026-11-02",
        usage="7,048,593/month · 4 dependents",
        listed_in=2,
        packages=[{"manager": "pypi", "name": "stamina", "confirmed_by": "manifest"}],
    )
    mirror = candidate(
        "tool",
        url="https://codeberg.org/o/tool",
        license="NOASSERTION",
        quality_notes="unclear license",
        in_registry="in_use",
    )
    data = result(
        stamina,
        mirror,
        unavailable={"npm": "HTTP 502", "repos/o/gone": "HTTP 404"},
        not_found=["o/gone"],
        unresolved_names=["other"],
    )
    assert terminal.view(data, ["Data: X"], PLAIN) == (
        """\
Query: retry http requests

 1  hynek/stamina  ★ 1,482 · MIT · pushed 2026-12-14
    Production-grade retries
    7,048,593/month · 4 dependents · 2 lists · released 2026-11-02
    stamina (pypi, its own manifest)
 2  tool           stars ? · license unclear · push ?
    description ?
    ! unclear license
    in your registry: in_use
    https://codeberg.org/o/tool

--table: also open issues, owner, scorecard and sources
Named by the model, not among the candidates (not checked; search by name): other

Unavailable: npm (HTTP 502)
Sources checked: 2 · neighbor topics: 0 · not applicable: 0 (names: --table)
Candidates not found on GitHub (404), dropped: 1
?: not checked, or the source does not say
Data: X"""
    )


def test_ten_candidates_by_default_and_all_with_the_flag():
    many = result(*(candidate(f"o/a{i}") for i in range(12)))
    text = terminal.view(many, [], PLAIN)
    assert "o/a9" in text and "o/a10" not in text and "Top 10 of 12 candidates" in text
    everything = terminal.view(many, [], PLAIN, everything=True)
    assert "o/a11" in everything and "Top" not in everything


@pytest.mark.parametrize("width", [40, 59, 80, 100])
def test_a_judged_result_with_web_candidates_fits_the_width_without_markdown_escapes(width):
    data = json.loads(JUDGED.read_text(encoding="utf-8"))
    data["candidates"][0] |= {"description": "漢字かな" * 40, "quality_notes": "archived, " * 20}
    data["judge"]["reason"], data["judge"]["verdict"] = "no [link](x) | `code`", None
    text = terminal.view(data, [], terminal.Screen(width))
    assert "\\" not in text and "no [link](x) | `code`" in " ".join(text.split())
    assert text.count("archived") == 20 and "漢字かな" in text
    assert "judge: fit:" in text and "model's words (unverified)" in " ".join(text.split())
    assert "met: SQLite support:" in " ".join(text.split())
    for row in text.splitlines():  # only a single word (an address) may be wider
        assert terminal.cells(row) <= width or len(row.removeprefix("- ").split()) == 1, row


def test_outside_text_brings_no_colour_and_no_line_break():
    bad = "a\x1b[31mred\u2028next\u2029line"
    data = result(
        candidate(description=bad, quality_notes=bad, judge=bad, url=f"https://e.example/{bad}"),
        query=bad,
        unavailable={bad: bad},
        unresolved_names=[bad],
        unverified=[{"name": bad, "url": bad}],
        model=bad,
        web={"note": bad, "candidates": [{"name": bad, "urls": [bad], "reason": bad, "flag": []}]},
    )
    text = terminal.view(data, [bad], PLAIN)
    assert not {"\x1b", "\u2028", "\u2029"} & set(text)
    coloured = terminal.view(data, [bad], terminal.Screen(100, colour=True))
    assert "\x1b[1mo/a\x1b[0m" in coloured and "\x1b[33m    ! a[31mred next line" in coloured
    assert "\x1b[31m" not in coloured


def test_an_incomplete_result_says_so_first_and_last():
    rows = terminal.view(result(unavailable={"github-search": "502"}), [], PLAIN).splitlines()
    assert rows[0] == rows[-1] == "INCOMPLETE RESULT: github-search unavailable"
    assert "(no candidates)" in rows


def test_only_warnings_get_the_mark_and_other_notes_are_facts():
    """The notes come from their producers, so a new wording there shows up here."""
    row = candidate(
        recipes=["awesome", "tldr", "debian"],
        packaged_in=["brew formula", "brew cask"],
        brew_installs=848,
        listed_in=3,
    )
    notes = ["archived", *packages.package_note(row), *needs.recipe_note(row), "mirror"]
    row["quality_notes"] = ", ".join(notes)
    rows = terminal.view(result(row), [], PLAIN).splitlines()
    facts = (
        "    3 lists · brew formula · brew cask: 848 installs/30 days · described in tldr, debian"
    )
    assert facts in rows and "    ! archived, mirror" in rows
    unlisted = candidate(recipes=["awesome"], quality_notes="need texts: awesome")
    text = terminal.view(result(unlisted), [], PLAIN)
    assert "    described in awesome" in text and "!" not in text


def test_the_groups_of_the_relevance_check_are_headings_and_ranks_count_through():
    rows = [candidate(f"o/a{i}") for i in range(5)]
    for row, match in zip(rows, ("yes", "yes", "part", "no"), strict=False):
        row["match"] = match
    text = terminal.view(result(*rows), [], PLAIN).splitlines()
    kept = [
        line if line.endswith(":") else line.split()[0]
        for line in text
        if line.endswith(":") or "o/a" in line
    ]
    assert kept == [
        *("Does the job, by its name and description:", "1", "2"),
        *("Does a part of it:", "3", "Does not fit, or not checked:", "4", "5"),
    ]
    judged = terminal.view(result(*rows, judge={"verdict": None, "reason": "x"}), [], PLAIN)
    unchecked = terminal.view(result(candidate()), [], PLAIN)
    assert "Does " not in judged + unchecked


def test_the_legend_appears_only_with_an_unknown_value():
    known = candidate(stars=1, license="MIT", last_push="2026-12-01", description="Why?")
    assert terminal.UNKNOWN not in terminal.view(result(known), [], PLAIN)
    known["usage"] = "5/month · ? dependents"
    assert terminal.UNKNOWN in terminal.view(result(known), [], PLAIN)
