"""Proofs that were none: each case once gave a wrong "use" or eliminated the right tool."""

from datetime import date

import pytest

from builtalready.core import evidence, github_facts, judging, spec_rules, verdict

ABOUT = "A link checker for docs."
JOB = {"c": 1, "s": "met", "q": "A link checker for docs"}


def _verdict(spec, text="", *, state="unknown", quote="", **fields):
    """The verdict on one well-used MIT tool; the judge gives `state` for the condition C2."""
    given = spec_rules.from_input({"job": "link checker", **spec})
    conditions = [judging.job_condition(given, "x", False), *spec_rules.conditions(given)]
    tool = {
        "name": "o/tool", "url": "", "stars": 5000, "last_push": "2026-12-01",
        "last_release": "?", "license": "MIT", "language": "Go", "sources": [], "topics": [],
        "description": f"{ABOUT} {text}", **fields,
    }  # fmt: skip
    checks = [JOB, {"c": 2, "s": state, "q": quote}]
    judgment = verdict.judge_all(
        [(1, tool)], conditions, {"items": [{"id": 1, "checks": checks, "why": ""}]}
    )
    result = {"candidates": [tool], "sources_checked": ["model"], "unavailable": {}}
    context = ([(1, tool)], conditions, date(2026, 12, 24))
    return verdict.conclude(result, context, judgment, [])["verdict"], judgment[1]["o/tool"][2]


@pytest.mark.parametrize(
    ("spec", "text", "state", "expected"),
    [
        ({"must": ["supports open source LLMs"]}, "", "unknown", ("verify", "unknown")),
        (
            {"must_not": ["requires a proprietary API key"]},
            "Requires a proprietary API key.",
            "violated",
            ("no-strong-candidate", "violated"),
        ),
        (
            {"must": ["detects GPL dependencies"]},
            "Detects GPL dependencies.",
            "met",
            ("use", "met"),
        ),
        (
            {"must_not": ["detects GPL dependencies"]},
            "Detects GPL dependencies.",
            "violated",
            ("no-strong-candidate", "violated"),
        ),
        (
            {"must_not": ["requires a proprietary license"]},
            "Requires a proprietary license.",
            "violated",
            ("no-strong-candidate", "violated"),
        ),
        ({"must": ["open source"]}, "", "unknown", ("use", "met")),
    ],
)
def test_the_tools_license_decides_only_statements_about_its_license(spec, text, state, expected):
    assert _verdict(spec, text, state=state, quote=text.strip(".")) == expected


@pytest.mark.parametrize(
    ("text", "license_", "state"),
    [
        ("GPL-compatible license", "MIT", None),
        ("detects GPL dependencies", "NOASSERTION", None),
        ("requires GPL software", "MIT", None),
        ("MIT license required", "MIT", "met"),
        ("requires a permissive license", "GPL-3.0", "violated"),
        ("without a GPL license", "MIT", "met"),
        ("without a GPL license", "GPL-3.0", "violated"),
        ("has an MIT license", "MIT", "met"),
        ("permissive license such as MIT", "GPL-3.0", "violated"),
        ("OSI-approved open source license", "GPL-3.0", "met"),
        ("free and open source", "MIT", "met"),
        ("BSD 3-Clause or GPLv2 licensed", "MIT", "violated"),
        ("imports open-source vulnerability feeds", "MIT", None),
    ],
)
def test_a_license_statement_has_no_other_words(text, license_, state):
    assert github_facts.license_state(text, "must", license_) == state


def test_an_excluded_license_requirement_is_decided_by_the_license():
    text = "GPL license required"
    spec = {"must_not": [text]}
    found = _verdict(spec, text, state="violated", quote=text, license="GPL-3.0")
    assert found == ("no-strong-candidate", "violated")
    assert _verdict(spec, license="MIT") == ("use", "met")


@pytest.mark.parametrize(
    ("condition", "topics", "satisfies"),
    [
        ("no Docker", ["docker"], False),
        ("not cloud-based", ["cloud"], False),
        ("cannot phone home", ["phone", "home"], False),
        ("cookie-free", ["cookie", "free"], False),
        ("PDF export", ["export"], False),
        ("PDF export", ["pdf", "export"], True),
        ("MCP server", ["server"], False),
        ("runs on Java", ["javascript"], False),
        ("runs on Windows", ["window-manager"], False),
        ("runs on Windows", ["windows"], True),
        ("self-hosting", ["self-hosted"], True),
        ("runs locally", ["localization"], False),
        ("must run over HTTP", ["http"], False),  # stays as careful as before
        ("uses S3", ["s3"], False),
    ],
)
def test_a_topic_proves_only_the_same_words_and_never_an_absence(condition, topics, satisfies):
    assert evidence.topic_satisfies(condition, topics) is satisfies


def test_a_topic_does_not_prove_a_negated_must():
    assert _verdict({"must": ["no Docker"]}, topics=["docker"]) == ("verify", "unknown")


OFFLINE, WINDOWS = {"must": ["works offline"]}, {"must": ["supports Windows"]}


@pytest.mark.parametrize(
    ("spec", "text", "quote"),
    [
        (OFFLINE, "It cannot work offline.", "It cannot work offline"),
        (OFFLINE, "It cannot work offline.", "work offline"),
        (WINDOWS, "Windows support is not available yet.", "Windows support"),
        (WINDOWS, "Windows support is currently not available.", "Windows support"),
        (WINDOWS, "Windows support cannot be offered.", "Windows support"),
        (WINDOWS, "Windows support: not yet.", "Windows support"),
        (WINDOWS, "Not slow, Windows support is not ready.", "Not slow, Windows support"),
    ],
)
def test_a_denied_sentence_is_no_proof_however_the_quote_is_cut(spec, text, quote):
    assert _verdict(spec, text, state="met", quote=quote) == ("verify", "unknown")


@pytest.mark.parametrize(
    ("spec", "sentence"),
    [
        (OFFLINE, "It cannot work offline"),
        (WINDOWS, "Windows support is not available yet"),
        (WINDOWS, "Windows support is currently not available"),
        (WINDOWS, "Windows is not supported"),
        (WINDOWS, "Windows and macOS are not supported"),
        (WINDOWS, "No Windows support yet"),
        (WINDOWS, "Windows support: not yet"),
        (WINDOWS, "Windows support: no"),
        (WINDOWS, "Windows support (not yet available)"),
        (WINDOWS, "It does not support Windows"),
    ],
)
def test_a_whole_denied_sentence_breaks_the_condition_and_never_meets_it(spec, sentence):
    assert _verdict(spec, sentence, state="met", quote=sentence) == ("verify", "unknown")
    broken = ("no-strong-candidate", "violated")
    assert _verdict(spec, sentence, state="violated", quote=sentence) == broken


def test_cannot_run_without_a_thing_requires_it():
    spec, sentence = {"must_not": ["requires Docker"]}, "It cannot run without Docker"
    broken = ("no-strong-candidate", "violated")
    assert _verdict(spec, sentence, state="violated", quote=sentence) == broken
    assert _verdict(spec, sentence, state="met", quote=sentence)[1] == "unknown"


@pytest.mark.parametrize(
    "text",
    [
        "Windows support, not macOS.",
        "Windows support you do not have to pay for.",
        "Windows support if you do not use the old shell.",
        "Windows support, not only for servers.",
        "Windows support and never a crash.",
        "Windows support. Not for phones.",
        "Windows support without an account.",
    ],
)
def test_a_negation_in_the_next_statement_does_not_void_the_quote(text):
    assert _verdict(WINDOWS, text, state="met", quote="Windows support") == ("use", "met")


@pytest.mark.parametrize(
    ("field", "value", "exclusion", "kept"),
    [
        ("language", "Python", "requires Python 2", True),
        ("language", "PHP", "requires PHP-FPM", True),
        ("language", "C", "written in C++", True),
        ("language", "Go", "requires users to go through a cloud account", True),
        ("platform", "Linux", "requires a Linux VM", True),
        ("platform", "Linux", "runs only on Linux", True),
        ("language", "Python", "Implemented in Python.", False),
        ("language", "Python", "Python", False),
        ("platform", "Windows", "runs on Windows", False),
    ],
)
def test_a_stated_choice_goes_only_if_the_exclusion_says_exactly_that(
    field, value, exclusion, kept
):
    spec = spec_rules.from_input({field: value, "must_not": [exclusion]})
    assert any(entry.get("field") == field for entry in spec_rules.conditions(spec)) is kept


def test_a_stated_language_stays_a_requirement_beside_an_exclusion_that_mentions_it():
    spec = {"language": "Python", "must_not": ["requires Python 2"]}
    assert _verdict(spec, language="Rust") == ("verify", "unknown")


@pytest.mark.parametrize(
    ("text", "topics", "state"),
    [
        ("based on a cloud service", ["cloud"], "unknown"),
        ("built on top of another database", ["database"], "unknown"),
        ("built with a heavy framework", ["framework"], "unknown"),
        ("built on top of Electron", ["electron"], "violated"),
        ("built with Tauri or Electron", ["electron"], "violated"),
    ],
)
def test_a_build_exclusion_reads_a_named_framework_not_a_kind_of_thing(text, topics, state):
    assert github_facts.build_state(text, "Go", topics) == state
