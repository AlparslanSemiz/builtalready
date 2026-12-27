"""An excluded service that is optional is not required."""

import pytest

from builtalready.core.judgment import alternatives, evidence


@pytest.mark.parametrize(
    ("condition", "quote", "expected"),
    [
        ("requires Redis", "comes with a built-in memory store", True),
        ("requires Redis", "in-memory store by default", True),
        ("requires Redis", "Redis is optional", True),
        ("requires Redis", "Optionally use Redis as a backend", True),
        ("requires PostgreSQL", "SQLite is the default database", True),
        ("requires Redis", "Redis is not optional", False),
        ("requires Redis", "there is no built-in memory store", False),
        ("requires Redis", "an in-memory data structure library", False),
        ("requires Redis", "Redis is the default store", False),
        ("requires Redis", "embedded in your app", False),
        ("requires Redis", "requires Redis, an in-memory store", False),
        ("requires Redis", "built-in Redis store", False),
        ("requires Redis", "supports Redis and a built-in memory store", True),
        ("requires Redis", "zero dependencies", False),  # a library, not a service
        ("requires Docker", "comes with a built-in memory store", False),
        ("requires lodash", "zero dependencies", True),
        ("requires Redis", "PostgreSQL is optional", False),
    ],
)
def test_an_alternative_or_the_word_optional_shows_that_it_is_not_needed(
    condition, quote, expected
):
    assert alternatives.is_optional(condition, quote) is expected


def test_the_quote_must_stand_in_the_text():
    condition = {"kind": "must_not", "text": "requires Redis"}
    check = {"s": "met", "q": "comes with a built-in memory store"}
    text = evidence.text("A rate limiter. It comes with a built-in memory store and more.")
    assert evidence.directed(condition, check, text, "o/a")
    assert not evidence.directed(condition, check, evidence.text("A rate limiter."), "o/a")


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        ("A sandbox for Windows. No Docker or WSL required.", "No Docker or WSL required", True),
        ("A sandbox for Linux. No Docker or WSL required.", "No Docker or WSL required", False),
        ("A sandbox for Windows. It requires WSL.", "It requires WSL", False),
    ],
)
def test_a_condition_of_two_parts_needs_both(text, quote, expected):
    condition = {"kind": "must", "text": "works on Windows without WSL"}
    check = {"s": "met", "q": quote}
    assert evidence.directed(condition, check, evidence.text(text), "o/a") is expected


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("### 💪🏻 Non-Docker", "Non-Docker"),
        ("### Run without Docker", "Run without Docker"),
        ("## Installation without Docker", "Installation without Docker"),
        ("## Why it cannot run without Docker", ""),
        ("## Can I run it without Docker?", ""),
        ("It runs without Docker", ""),  # a sentence is the judge's to quote
        ("## Known problems without Docker", ""),
    ],
)
def test_a_heading_for_a_way_without_it(line, found):
    assert alternatives.heading_without("docker", f"# Tool\n\n{line}\n") == found


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        (
            "## Installing from Source\n### Needs\npnpm i\n## With Docker\ndocker up",
            "Installing from Source",
        ),
        ("## Install from source\ndocker build .\n## Usage\n", ""),  # still a container
        ("## Usage\nBuild it from source.\n", ""),
    ],
)
def test_a_section_that_installs_from_source_is_a_way_without_docker(readme, expected):
    assert alternatives.heading_without("docker", readme) == expected
