"""A denied or negated sentence is no proof, and a denial of something else costs none."""

from datetime import date

import pytest

from builtalready.core.install import denials
from builtalready.core.judgment import (
    evidence,
    judging,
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
        (WINDOWS, "Roadmap for next year: Windows support.", "Windows support"),  # 4-word label
        (WINDOWS, "No Windows support off the shelf.", "Windows support"),  # no "switched off"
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


@pytest.mark.parametrize("sentence", ["It cannot run without Docker", "Cannot run without Docker"])
def test_cannot_run_without_a_thing_requires_it(sentence):
    spec = {"must_not": ["requires Docker"]}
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
        "Windows support takes work off your team.",  # no "switched off"
        "Has no dependency: Windows support.",  # "has no" is a sentence, not a label
        "Windows support for free.",  # "free" two words later denies nothing
        "Windows support, unlike what the old tool has: it has no. ",  # ends in "has no"
    ],
)
def test_a_negation_in_the_next_statement_does_not_void_the_quote(text):
    assert _verdict(WINDOWS, text, state="met", quote="Windows support") == ("use", "met")


NO_TELEMETRY, SENDS = {"must": ["no telemetry"]}, {"must_not": ["sends telemetry"]}


@pytest.mark.parametrize(
    "text",
    [
        "Telemetry cannot be disabled.",
        "Telemetry can't be disabled.",
        "Telemetry cannot be turned off.",
        "Telemetry can not be switched off.",
        "Telemetry cannot be avoided.",
        "Telemetry cannot be removed.",
        "Telemetry cannot be opted out of.",
        "Telemetry cannot be skipped.",
        "You cannot turn telemetry off.",
        "There is no way to disable telemetry.",
        "Telemetry is not optional.",
    ],
)
def test_what_cannot_be_switched_off_is_there(text):
    quote = text.strip(".")
    assert _verdict(NO_TELEMETRY, text, state="met", quote=quote) == ("verify", "unknown")
    assert _verdict(SENDS, text, state="met", quote=quote)[1] == "unknown"
    for spec in (NO_TELEMETRY, SENDS):
        broken = _verdict(spec, text, state="violated", quote=quote)
        assert broken == ("no-strong-candidate", "violated")


@pytest.mark.parametrize(
    "text",
    [
        "Windows is unsupported.",
        "Windows support is currently unavailable.",
        "Windows support is missing.",
        "Windows support has been dropped.",
        "Windows support was removed.",
        "Windows support is planned.",
        "Windows support is coming soon.",
        "Windows support is on the roadmap.",
        "Windows support is a work in progress.",
        "Windows has no support.",
        "Lacks Windows support.",
        "Still lacking Windows support.",
        "Roadmap: Windows support.",
        "Not yet supported: Windows and macOS.",
        "There is no support yet for Windows.",
        "We do not currently have plans to support Windows.",
    ],
)
def test_a_denial_in_other_words_proves_no_support(text):
    met = _verdict(WINDOWS, text, state="met", quote=text.strip("."))
    assert met == ("verify", "unknown")


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("Windows support (experimental) is not available.", "Windows support"),
        ("Windows support is, unfortunately, not available.", "Windows support is"),
        ("Windows support (via WSL) has been dropped.", "Windows support"),
        ("Windows support, sadly, is missing.", "Windows support"),
        ("Linux, macOS, Windows support (planned).", "Windows support"),
        ("Lacks Windows support.", "Windows support"),
    ],
)
def test_the_sentence_around_a_cut_quote_counts(text, quote):
    met = _verdict(WINDOWS, text, state="met", quote=quote)
    assert met == ("verify", "unknown")


@pytest.mark.parametrize(
    "text",
    ["It is unable to work offline.", "It fails to work offline.", "Impossible to work offline."],
)
def test_a_denied_ability_is_none(text):
    met = _verdict({"must": ["works offline"]}, text, state="met", quote=text.strip("."))
    assert met == ("verify", "unknown")
    broken = _verdict({"must": ["works offline"]}, text, state="violated", quote=text.strip("."))
    assert broken == ("no-strong-candidate", "violated")


@pytest.mark.parametrize(
    ("condition", "text"),
    [
        ("supports Windows", "Windows support (experimental) is available."),
        ("supports Windows", "Supports Windows, macOS support is planned."),
        ("supports Windows", "Works on Windows and is not limited to macOS."),
        ("finds missing translations", "Finds missing translations."),
        ("detects unsupported files", "Detects unsupported files in a folder."),
        ("can disable telemetry", "Telemetry can be disabled."),
        ("runs on the command line", "A no-frills tracker which runs on the command line."),
        ("background workers", "Background workers claim jobs without blocking each other."),
    ],
)
def test_a_denial_of_something_else_costs_no_proof(condition, text):
    met = _verdict({"must": [condition]}, text, state="met", quote=text.strip("."))
    assert met == ("use", "met")


@pytest.mark.parametrize("quote", ["", "keyboard shortcuts for every control"])
def test_a_condition_with_a_negation_stays_one(quote):
    """ "control" once made "without mouse control" a wish for something present."""
    spec = {"must": ["without mouse control"]}
    text = "Keyboard shortcuts for every control."
    assert _verdict(spec, text, state="met", quote=quote)[1] == "unknown"


def test_a_denial_counts_however_far_before_in_its_statement():
    text = evidence.text("not " + "Windows support " * 500)
    check = {"s": "met", "q": "Windows support"}
    assert not evidence.directed({"kind": "must", "text": "supports Windows"}, check, text, "o/x")


@pytest.mark.parametrize(
    "text",
    [
        "Windows support is not slow.",
        "It is not hard to use on Windows.",
        "Windows is not the only platform.",
    ],
)
def test_a_negation_of_something_else_breaks_no_must(text):
    broken = _verdict(WINDOWS, text, state="violated", quote=text.strip("."))
    assert broken == ("verify", "unknown")


@pytest.mark.parametrize(
    "text",
    [
        "Windows is not supported.",
        "Windows is not ready.",
        "It does not natively support Windows.",
        "It does not run on Windows.",
        "Never tested on Windows.",
        "No Windows support.",
        "Windows support is absent.",
        "It does not attempt to support Windows.",
    ],
)
def test_a_plain_absence_breaks_a_must(text):
    broken = _verdict(WINDOWS, text, state="violated", quote=text.strip("."))
    assert broken == ("no-strong-candidate", "violated")


@pytest.mark.parametrize(
    ("text", "expected"),
    [("It is not built with Electron.", ("use", "met")), ("", ("no-strong-candidate", "violated"))],
)
def test_a_topic_does_not_dispute_an_absence_that_the_readme_proves(text, expected):
    """The topic "electron" can also name what the tool replaces."""
    spec, quote = {"must_not": ["built with Electron"]}, "not built with Electron"
    assert _verdict(spec, text, state="met", quote=quote, topics=["electron"]) == expected


@pytest.mark.parametrize(
    "said",
    [
        "widget at pypi.org is run by a third party.",
        "The package named widget on PyPI is a clone we have no relation with.",
        "The PyPI name was grabbed by a bot.",
        "Someone registered `widget` on PyPI; that one is not us.",
        "Das Paket auf PyPI ist nicht von uns.",
        "PyPI'deki paket bize ait değil.",
    ],
)
def test_more_wordings_of_a_warning(said):
    assert denials.warns_of_copies(said, "pypi")


@pytest.mark.parametrize(
    "text",
    [
        "The pip package widget is published by someone we don't know.",
        "The package on PyPI was uploaded by somebody I do not know.",
    ],
)
def test_a_publisher_whom_the_authors_do_not_know_is_a_stranger(text):
    assert denials.warns_of_copies(text, "pypi")


@pytest.mark.parametrize(
    ("text", "warns"),
    [
        ("The package on PyPI contains malware.", True),
        ("The widget on PyPI steals credentials.", True),
        ("There is a lookalike on PyPI, do not install it.", True),
        ("The PyPI release is a knock-off.", True),
        ("This tool finds malware on PyPI.", False),
    ],
)
def test_blunt_words_about_a_copy(text, warns):
    assert denials.warns_of_copies(text, "pypi") is warns
