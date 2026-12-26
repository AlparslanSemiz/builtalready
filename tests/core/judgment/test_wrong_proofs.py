"""Proofs that were none: each case once gave a wrong "use" or eliminated the right tool."""

import time
from datetime import date

import pytest

from builtalready.core.judgment import (
    disputes,
    evidence,
    github_facts,
    judging,
    proof,
    topic_proof,
    verdict,
)
from builtalready.core.need import spec_rules
from builtalready.core.result import ModelState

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
    result = {
        "candidates": [tool],
        "sources_checked": ["model"],
        "model_state": ModelState("answered"),
        "unavailable": {},
    }
    context = verdict.Context([(1, tool)], conditions, date(2026, 12, 24))
    return verdict.conclude(result, context, judgment, [])["verdict"], judgment.states["o/tool"][2]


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
    assert topic_proof.topic_satisfies(condition, topics) is satisfies


OFFLINE, WINDOWS = {"must": ["works offline"]}, {"must": ["supports Windows"]}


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


@pytest.mark.parametrize(
    ("condition", "topics", "state"),
    [
        ("built with Electron and React", ["electron"], "violated"),
        ("built with React and Electron", ["electron"], "violated"),
        ("built with Qt, Tauri, and Electron", ["electron"], "violated"),
        ("built with Nuxt", ["nuxt"], "violated"),  # the shortest name that counts
        ("made with an Electron shell", ["electron"], "violated"),
        ("based on a cloud service", ["cloud"], "unknown"),
        ("built with a web framework and a database", ["web", "database"], "unknown"),
    ],
)
def test_each_named_framework_breaks_an_exclusion(condition, topics, state):
    assert github_facts.build_state(condition, "Go", topics) == state


TOPICS = ["windows", "support"]


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        # whatever the wording: these quotes prove nothing, but the judge has read a denial
        ("Windows users are out of luck.", "Windows users are out of luck", ("verify", "unknown")),
        ("Windows? Ha.", "a quote that is not there", ("verify", "unknown")),
        ("Windows support is no longer missing.", "Windows support", ("verify", "unknown")),
        # and these prove the denial
        *(
            (text, quote, ("no-strong-candidate", "violated"))
            for text, quote in [
                ("Windows support is not available due to missing drivers.",) * 2,
                ("Not supported: Windows is not supported.", "Windows is not supported"),
            ]
        ),
    ],
)
def test_topics_never_overrule_the_judge(text, quote, expected):
    given = {"text": text, "quote": quote.strip("."), "topics": TOPICS}
    assert _verdict(WINDOWS, state="violated", **given) == expected
    assert _verdict(WINDOWS, text, topics=TOPICS) == ("use", "met")  # the judge found nothing


def test_topics_never_overrule_the_judge_about_the_job():
    tool = {"name": "o/x", "description": "A list of links.", "topics": ["link-checker"]}
    job = [{"kind": "job", "text": "link checker", "origin": "stated"}]
    for state, expected in (("unknown", "met"), ("violated", "unknown")):
        checks = [{"c": 1, "s": state, "q": "not in the text"}]
        assert judging.proven(tool, job, checks) == {1: expected}


@pytest.mark.parametrize(
    "unit", ["Windows support ", "a, ", "(a) ", "is, ", "no ", "Not yet: ", " ", "\n", ": "]
)
@pytest.mark.parametrize("start", ["not ", "Not supported: ", ""])
def test_hostile_texts_take_linear_time(unit, start):
    """Sixteen times the text takes about sixteen times as long, not 256 times."""
    condition = {"kind": "must", "text": "supports Windows"}

    def seconds(n):
        times = []
        for _ in range(3):
            head = time.perf_counter()
            text = evidence.text(start + unit * n)
            for state in ("met", "violated"):
                check = {"s": state, "q": "Windows support"}
                evidence.directed(condition, check, text, "o/tool")
            evidence.text_mentions("Windows support", text)
            times.append(time.perf_counter() - head)
        return min(times)

    small, large = seconds(500), seconds(8_000)
    assert large < 64 * max(small, 5e-5), (small, large)


ELECTRON = {"must_not": ["built with Electron"]}


@pytest.mark.parametrize(
    ("spec", "text", "quote"),
    [
        ({"must_not": ["requires Docker"]}, "Docker is indispensable.", "not present in text"),
        ({"must_not": ["requires Docker"]}, "", ""),
        ({"must": ["supports Windows"]}, "Windows support is not slow.", "Windows support is"),
        ({"must": ["self-hosted"]}, "Self-hosted deployment is not difficult.", "Self-hosted"),
    ],
)
def test_a_violation_without_proof_blocks_use_and_eliminates_nothing(spec, text, quote):
    """Whatever the wording: the judge and the rules disagree, so nobody knows."""
    assert _verdict(spec, text, state="violated", quote=quote) == ("verify", "unknown")


def test_topics_do_not_eliminate_against_a_quote_of_the_judge():
    text = "Uses Tauri; Electron support is unavailable."
    cleared = _verdict(ELECTRON, text, state="met", quote=text, topics=["electron"])
    assert cleared == ("verify", "unknown")
    invented = _verdict(
        ELECTRON, text, state="met", quote="no Electron at all", topics=["electron"]
    )
    assert invented == ("no-strong-candidate", "violated")
    silent = {"must_not": ["built with Electron and React"]}
    assert _verdict(silent, topics=["electron"]) == ("no-strong-candidate", "violated")


def test_the_reader_learns_what_the_judge_disputes():
    conditions = [
        {"kind": "job", "text": "x", "origin": "stated"},
        {"kind": "must_not", "text": "requires Docker", "origin": "stated"},
        {"kind": "must", "text": "is fast", "origin": "assumed"},
    ]
    states = {1: "met", 2: "unknown", 3: "unknown"}
    said = [{"c": i, "s": "violated", "q": ""} for i in (2, 3)]
    disputed = proof.disputed({"name": "o/x"}, conditions, said, states)
    assert disputed == [2]  # an assumption never blocks "use"
    shown = verdict.details("o/x", conditions, states, disputed)
    assert shown["verify"] == [f"not: requires Docker ({disputes.NOTE})"]
    assert shown["exclusions_unknown"] == []


def test_a_field_of_github_settles_a_condition():
    spec = {"must": ["MIT license"]}
    assert _verdict(spec, state="violated", quote="no such text") == ("use", "met")


def test_a_text_with_a_lone_surrogate_reaches_the_judge():
    tool = {"name": "o/x", "judge_readme": "Fast \ud800 tool"}
    spec = spec_rules.from_input({"job": "link checker"})
    prompt = judging.build_prompt(spec, [], [(1, tool)], "x")
    assert "Fast ? tool" in prompt and prompt.encode()
