"""The list for a terminal (pure): its layout, what is cut, and what outside text cannot do."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from builtalready.core.failures import Side
from builtalready.core.install import brew_search
from builtalready.core.judgment import summary
from builtalready.core.view import render, terminal
from builtalready.sources.local import needs
from tests import factories

JUDGED = Path(__file__).parents[2] / "data" / "output" / "deep-judged-all.json"
PLAIN = terminal.Screen(100)


def candidate(name="o/a", **fields):
    return factories.candidate(name, **fields)


def result(*candidates, **fields):
    made = {"query": "retry http requests", "sources_checked": ["hn", "npm"], "neighbors": []}
    return factories.result(*candidates, **made | fields)


def test_the_whole_view_of_a_result():
    stamina = candidate(
        "hynek/stamina",
        description="Production-grade retries",
        stars=1482,
        license="MIT",
        last_push="2026-12-14",
        last_release="2026-11-02",
        monthly_downloads=7_048_593,
        dependents=4,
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
        unavailable={"npm": "HTTP 502", Side("repos", "o/gone"): "HTTP 404"},
        not_found=["o/gone"],
        unresolved_names=["other"],
    )
    assert terminal.view(data, ["Data: X"], PLAIN) == (
        """\
Query: retry http requests

 1  hynek/stamina  ★ 1,482 · MIT · pushed 2026-12-14
    Production-grade retries
    7.0M downloads/month · 4 dependents · in 2 curated lists · released 2026-11-02
    package: stamina (pypi, confirmed)
 2  tool           stars ? · license unclear · push ?
    no description
    ! unclear license
    in the registry: in_use
    https://codeberg.org/o/tool

--table: also open issues + PRs, owner, scorecard and sources

Unavailable: npm (HTTP 502)
?: not checked, or the source does not say
Data: OSSInsight, ecosyste.ms, Stack Exchange, tldr-pages, Debian, GitHub (see --table)"""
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
    for row in text.splitlines():  # only an address or a name may be wider
        words = row.removeprefix("- ").split()
        whole = len(words) == 1 and words[0].isascii() and "/" in words[0]
        assert terminal.cells(row) <= width or whole, row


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
    notes = ["archived", *brew_search.package_note(row), *needs.recipe_note(row), "mirror"]
    row["quality_notes"] = ", ".join(notes)
    rows = terminal.view(result(row), [], PLAIN).splitlines()
    facts = "in 3 curated lists · brew formula · brew cask: 848 installs/30 days · mirror"
    text = " ".join(" ".join(rows).split())
    assert facts in text and "described by" not in text  # that is for the table
    assert "    ! archived" in rows
    unlisted = candidate(recipes=["awesome"], quality_notes="need texts: awesome")
    text = terminal.view(result(unlisted), [], PLAIN)
    assert "described by" not in text and "!" not in text


def test_the_groups_of_the_relevance_check_are_headings_and_ranks_count_through():
    rows = [candidate(f"o/a{i}") for i in range(5)]
    for row, match in zip(rows, ("yes", "yes", "part", "no"), strict=False):
        row["match"] = match
    text = terminal.view(result(*rows), [], PLAIN).splitlines()
    text = text[text.index("Does the job, by its name and description:") :]
    kept = [
        line if line.endswith(":") else line.split()[0]
        for line in text
        if (line.endswith(":") and not line.startswith("Top")) or "o/a" in line
    ]
    assert kept == [
        *("Does the job, by its name and description:", "1", "2"),
        *("Does a part of it:", "3", "Does not fit, or not checked:", "4"),
    ]
    judged = terminal.view(result(*rows, judge={"verdict": None, "reason": "x"}), [], PLAIN)
    unchecked = terminal.view(result(candidate()), [], PLAIN)
    assert "Does " not in judged + unchecked


def test_the_legend_appears_only_with_an_unknown_value():
    known = candidate(stars=1, license="MIT", last_push="2026-12-01", description="Why?")
    assert terminal.UNKNOWN not in terminal.view(result(known), [], PLAIN)
    known["license"] = "?"
    assert terminal.UNKNOWN in terminal.view(result(known), [], PLAIN)


def test_a_very_narrow_terminal_gets_the_view_of_the_smallest_width():
    """It looped for ever; an own process, so that a relapse fails instead of hanging."""
    code = (
        "from builtalready.core.view import terminal as t\n"
        "from tests.core.view.test_terminal import candidate, result\n"
        "data = result(candidate(description='a tool for many things ' * 9))\n"
        "print(t._cut('abc', 0) == t._cut('abc', -3) == '', "
        "t.view(data, [], t.Screen(4)) == t.view(data, [], t.Screen(40)))"
    )
    root = Path(__file__).parents[3]
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert run.stdout.split() == ["True", "True"], run.stderr


def test_wide_and_unbroken_text_stays_inside_the_width():
    assert terminal.cells("\u2764\ufe0f") == terminal.cells("1\ufe0f\u20e3") == 2
    assert terminal.cells("\u2764") == 1
    hearts = "\u2764\ufe0f" * 30
    data = result(candidate(description=hearts, quality_notes=hearts), query="界" * 30 + " end")
    data["model"] = "x" * 150
    rows = terminal.view(data, ["X"], terminal.Screen(40)).splitlines()
    assert max(terminal.cells(row) for row in rows) <= 40
    assert "界" * 20 in rows and "界" * 10 + " end" in rows


def test_unchecked_conditions_are_named_under_the_query_in_list_and_table():
    data = result(candidate(), conditions_checked=False)
    for text in (terminal.view(data, [], terminal.Screen(150)), render.table(data, [])):
        assert text.splitlines()[1] == render.UNCHECKED.format(
            "the conditions in the need", ", for example"
        )
    data = result(candidate())
    assert "not checked (a quick" not in terminal.view(data, [], PLAIN) + render.table(data, [])


def test_unchecked_conditions_take_the_promise_out_of_the_heading():
    row = candidate("o/a", match="yes")
    shown = terminal.view(result(row, conditions_checked=False), [], PLAIN)
    assert "May do the job (what is not checked stands above):" in shown
    assert "Does the job" not in shown


def test_a_search_without_the_local_catalog_says_how_to_get_it():
    found = result(not_applicable={"catalog": "no catalog on this machine (x)"})
    for text in (terminal.view(found, [], PLAIN), render.table(found, [])):
        assert "builtalready setup" in text
    assert "builtalready setup" not in terminal.view(result(), [], PLAIN)


def test_a_long_description_gets_a_second_line_and_no_third():
    rows = terminal._shortened("word " * 60, 40)
    assert (
        len(rows) == 2 and rows[1].endswith("…") and all(terminal.cells(row) <= 40 for row in rows)
    )
    assert terminal._shortened("short", 40) == [terminal.INDENT + "short"]


@pytest.mark.parametrize(
    ("text", "short"),
    [("3,559,974/month · 1,259 dependents", "3.6M/month · 1.3k dependents"), ("999", "999")],
)
def test_long_numbers_are_short_in_the_list(text, short):
    assert render.short_numbers(text) == short


def test_the_end_says_which_model_read_the_need_and_why_a_tool_is_gone():
    families = {"suggestion": "claude", "judge": "claude", "failed": {"search": "codex: limit"}}
    assert render.readers_line(families) == (
        "A model read your need: claude (off with --no-model). Without an answer: codex: limit"
    )
    assert render.readers_line({}) == ""
    rows = [candidate(judge="eliminated: needs MongoDB"), candidate("o/b", judge="fit: ok")]
    assert summary.eliminated_line(result(*rows)) == "Eliminated: o/a (needs MongoDB)"


def test_no_heading_stands_empty_when_a_group_begins_with_the_short_rows():
    rows = [candidate(f"o/a{i}", match="yes" if i < 5 else "part") for i in range(8)]
    text = terminal.view(result(*rows), [], PLAIN).splitlines()
    assert "More, in short:" not in text
    after = text[text.index("Does a part of it:") + 1]
    assert "o/a5" in after
    same = [candidate(f"o/a{i}", match="yes") for i in range(8)]
    assert "More, in short:" in terminal.view(result(*same), [], PLAIN).splitlines()
