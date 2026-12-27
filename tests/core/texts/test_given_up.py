"""Projects that declare themselves given up; descriptions from the catalog of GitHub."""

from datetime import date

import pytest

from builtalready.core import quality
from builtalready.core.selection import ranking
from builtalready.core.texts import given_up
from tests import factories

TODAY = date(2026, 12, 26)


@pytest.mark.parametrize(
    "description",
    [
        "DEPRECATED: Like diff but for PostgreSQL schemas",
        "[no longer maintained] Code mirror of a jQuery based WYSIWYG-editor.",
        "Deprecated in favour of Video.js 10; security updates only.",
        "OpenTracing API for Python. This library is DEPRECATED! https://example.org",
        "Morphological Analysis Plugin for ElasticSearch (No longer maintained)",
        "CasperJS is no longer actively maintained. Navigation scripting for PhantomJS",
        "DEPRECATED Java I/O library for Raspberry Pi",
        "ARCHIVED",
    ],
)
def test_the_description_declares_it(description):
    assert given_up.says_so(description)
    tool = factories.candidate(description=description, stars=3000, last_push="2026-12-20")
    assert "given up by the project" in quality.quality_notes(tool, TODAY)
    assert quality.is_neglected(tool, TODAY) and ranking.is_dead(tool, TODAY)


@pytest.mark.parametrize(
    "description",
    [
        "Finds deprecated APIs in your code",
        "Deprecated API finder for Kubernetes clusters",
        "Fork of tool X, which is no longer maintained",
        "A maintained fork of the abandoned library Y",
        "Drop-in replacement for the discontinued Z",
        "Archived web pages, searchable",
        "?",
    ],
)
def test_a_word_about_something_else_is_no_notice(description):
    assert not given_up.says_so(description)


def test_the_readme_counts_only_at_its_top_and_about_the_project():
    assert given_up.readme_says_so("# x\n\n**This project is no longer\nmaintained.**")
    assert not given_up.readme_says_so("The option `--old` is deprecated.")
    assert not given_up.readme_says_so("x " * 600 + "This project is deprecated.")


def test_a_rule_in_quotation_marks_is_no_notice():
    rule = 'A project is dropped if its owner says "this library is not maintained".'
    assert not given_up.readme_says_so(rule)
    assert given_up.readme_says_so("This library is not maintained.")


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        ("Ending Support: I decided to finish supporting HummusJS.", True),
        ("If you are looking for a maintained version you can move to MuhammaraJS", True),
        ("We decided to end support for Node 12.", False),
        ("We decided to stop supporting Python 3.8.", False),
    ],
)
def test_a_readme_that_ends_its_support_says_so(start, expected):
    assert given_up.readme_says_so(start) is expected


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        ("Moment.js is a legacy project, now in **maintenance mode**.", True),
        ("New features are not being accepted.", True),
        ("Has a maintenance mode page for your site.", False),
        ("A legacy project importer.", False),
    ],
)
def test_a_project_that_is_only_maintained(readme, expected):
    assert given_up.is_in_maintenance(readme) is expected


def test_a_project_that_another_one_replaced_says_so():
    assert given_up.readme_says_so("DurableSwarm is now replaced by the DBOS Agents SDK.")
    assert not given_up.readme_says_so("The old cache can now be replaced by a plugin.")


def test_a_notice_in_bold_counts():
    """react-sortable-hoc."""
    notice = "> This library is **no longer actively maintained**. It uses `find_node`."
    assert given_up.readme_says_so(notice)


@pytest.mark.parametrize(
    ("readme", "home"),
    [
        (
            "> The new source repository URL is <https://git.sheetjs.com/sheetjs/sheetjs>.",
            "https://git.sheetjs.com/sheetjs/sheetjs",
        ),
        (
            "This project has moved to [Codeberg](https://codeberg.org/a/b).",
            "https://codeberg.org/a/b",
        ),
        ("The documentation has moved to https://docs.example.com/x", ""),
        ("Moved to https://example.com/x", ""),
        ("This project moves files to https://example.com/x", ""),
    ],
)
def test_where_the_project_moved(readme, home):
    assert given_up.new_home(readme) == home


BADGE = "[![Build](https://img.shields.io/a.svg?style=x)](https://ci.example/a)\n"


def test_a_notice_behind_many_badges_is_read():
    """mebjas/html5-qrcode: 1,900 characters of badges stood before it."""
    readme = f"# a\n{BADGE * 30}\nScan codes.\n\n> **Maintenance mode.** Looking for help.\n"
    assert given_up.is_in_maintenance(readme)
    assert not given_up.is_in_maintenance("# a\nIt has a maintenance mode for your site.")


def test_an_announced_deprecation_is_the_end():
    said = "> [!WARNING]\n> We announced the deprecation of Sync + Realm SDKs in September 2024."
    assert given_up.readme_says_so(said)
