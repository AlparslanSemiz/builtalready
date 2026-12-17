"""The quotes shown to the reader: where each one stands, and what is kept after a second look."""

from builtalready.core import evidence, judging, proof, render
from builtalready.core.parsing import empty_candidate

JOB = {"kind": "job", "text": "lint markdown", "origin": "stated"}
MUST = {"kind": "must", "text": "runs offline", "origin": "stated"}
NOT = {"kind": "must_not", "text": "Docker", "origin": "stated"}
LICENSE = {"kind": "must", "text": "MIT license", "origin": "stated"}
CANDIDATE = {
    "name": "o/a",
    "url": "https://github.com/o/a",
    "description": "A markdown linter | fast",
    "judge_readme": "It requires Docker to run.",
    "extra_evidence": "The whole tool runs offline on your laptop.",
    "license": "MIT",
}
CHECKS = [
    {"c": 1, "s": "met", "q": "a markdown linter"},
    {"c": 2, "s": "met", "q": "runs offline on your laptop"},
    {"c": 3, "s": "violated", "q": "it requires Docker"},
    {"c": 4, "s": "met", "q": "made-up quote"},
]


def test_every_quote_names_the_text_it_stands_in():
    conditions = [JOB, MUST, NOT, LICENSE]
    states = judging.proven(CANDIDATE, conditions, CHECKS)
    entries = proof.of(CANDIDATE, conditions, CHECKS, states)
    assert [(e["condition"], e["state"], e["source"]) for e in entries] == [
        ("lint markdown", "met", "description"),
        ("runs offline", "met", "homepage or list"),
        ("Docker", "violated", "readme"),
        ("MIT license", "met", "github"),  # GitHub's field decides; the made-up quote is not shown
    ]
    assert [e["quote"] for e in entries][2:] == ["it requires Docker", ""]


def test_unknown_conditions_have_no_entry():
    states = judging.proven(CANDIDATE, [MUST], [{"c": 1, "s": "unknown", "q": ""}])
    assert proof.of(CANDIDATE, [MUST], [], states) == []


def test_the_second_look_replaces_confirms_or_contradicts():
    def entry(text, state, quote):
        return {"condition": text, "state": state, "quote": quote, "source": "readme"}

    first = [entry("a", "met", "old a"), entry("b", "met", "old b"), entry("c", "met", "old c")]
    second = [entry("a", "met", "new a"), entry("b", "violated", "new b"), entry("d", "met", "d")]
    states = {"a": "met", "b": evidence.CONFLICT, "c": "met", "d": "met", "e": "unknown"}
    quotes = [e["quote"] for e in proof.merge(first, second, states)]
    assert quotes == ["new a", "old b", "new b", "old c", "d"]


def test_the_table_shows_the_quotes_of_the_first_candidate_and_escapes_them():
    entry = {"condition": "x", "state": "met", "quote": "a | b\x1b[2J", "source": "readme"}
    judge = {"verdict": "inconclusive", "reason": ["y"], "counts": {}, "notes": []}
    counted = ("sources", "candidate", "pool", "judged", "conditions", "unproven", "not_judged")
    judge |= {"coverage": dict.fromkeys(counted, 1) | {"unproven_names": []}}
    judge |= {"details": {"candidate": "o/a", "proven": ["x"], "unknown": [], "violated": []}}
    candidate = empty_candidate("o/a", "https://github.com/o/a") | {"evidence": [entry]}
    result = {"query": "q", "candidates": [candidate], "registry_matches": [], "judge": judge}
    result |= {"sources_checked": ["hn"], "unavailable": {}, "not_applicable": {}}
    table = render.table(result, [])
    assert 'Evidence for o/a:\n- met: x: "a \\| b[2J" (readme)' in table
