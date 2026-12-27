"""The quotes shown to the reader: where each one stands, and what is kept after a second look."""

from datetime import date

import pytest

from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.judgment import evidence, github_facts, judging, proof, verdict
from builtalready.core.need import spec_rules
from builtalready.core.output_types import Evidence, EvidenceState
from builtalready.core.view import render
from tests import factories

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
ENTRY: Evidence = {
    "condition": "c",
    "kind": "must",
    "state": "met",
    "quote": "q",
    "source": "readme",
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
        ("not: Docker", "violated", "readme"),
        ("MIT license", "met", "github"),  # GitHub's field decides; the made-up quote is not shown
    ]
    assert [e["quote"] for e in entries][2:] == ["it requires Docker", ""]


def test_an_exclusion_that_a_tool_keeps_does_not_read_like_its_opposite():
    """An MIT tool had "GPL-licensed" as met and proven for "must not be GPL"."""
    refused = {"kind": "must_not", "text": "GPL-licensed", "origin": "stated"}
    wanted = {"kind": "must", "text": "GPL-licensed", "origin": "stated"}
    conditions = [JOB, refused, wanted]
    states = judging.proven(CANDIDATE, conditions, [])
    entries = proof.of(CANDIDATE, conditions, [], states)
    assert [(e["condition"], e["kind"], e["state"]) for e in entries] == [
        ("not: GPL-licensed", "must_not", "met"),
        ("GPL-licensed", "must", "violated"),
    ]
    shown = verdict.details("o/a", conditions, states)
    assert shown["proven"] == ["not: GPL-licensed"] and shown["violated"] == ["GPL-licensed"]
    assert proof.lines(entries)[0] == "- ok, not the case: GPL-licensed: (github)"
    prompt = judging.build_prompt(spec_rules.empty(), conditions, [(1, CANDIDATE)], "x")
    assert '"text": "GPL-licensed"' in prompt and "not: " not in prompt  # what the judge reads


def test_unknown_conditions_have_no_entry():
    states = judging.proven(CANDIDATE, [MUST], [{"c": 1, "s": "unknown", "q": ""}])
    assert proof.of(CANDIDATE, [MUST], [], states) == []


def test_the_second_look_replaces_confirms_or_contradicts():
    def entry(text: str, state: EvidenceState, quote: str) -> Evidence:
        return {
            "condition": text,
            "kind": "must",
            "state": state,
            "quote": quote,
            "source": "readme",
        }

    first = [entry("a", "met", "old a"), entry("b", "met", "old b"), entry("c", "met", "old c")]
    second = [entry("a", "met", "new a"), entry("b", "violated", "new b"), entry("d", "met", "d")]
    states = {"a": "met", "b": evidence.CONFLICT, "c": "met", "d": "met", "e": "unknown"}
    quotes = [e["quote"] for e in proof.merge(first, second, states)]
    assert quotes == ["new a", "old b", "new b", "old c", "d"]


def test_a_quote_that_does_not_give_the_final_state_is_not_shown():
    """A second look that calls the proven job violated does not change its state."""
    quote: Evidence = {**ENTRY, "condition": "job", "quote": "old"}
    against: Evidence = {**quote, "state": "violated", "quote": "new"}
    assert proof.merge([quote], [against], {"job": "met"}) == [quote]
    assert proof.merge([], [against], {"job": "unknown"}) == []


def test_the_table_shows_the_quotes_of_the_first_candidate_and_escapes_them():
    entry: Evidence = {**ENTRY, "condition": "x", "quote": "a | b\x1b[2J"}
    link: Evidence = {**entry, "quote": "fast ![x](https://evil.example)"}
    assert proof.lines([link]) == [
        r'- met: x: "fast !\[x\]\(https://evil.example\)" (readme)'
    ]  # no image or link in the terminal, an editor or a pull request
    judge = {"verdict": "inconclusive", "reason": ["y"], "counts": {}, "notes": []}
    counted = ("sources", "candidate", "pool", "judged", "conditions", "unproven", "not_judged")
    judge |= {"coverage": dict.fromkeys(counted, 1) | {"unproven_names": []}}
    judge |= {"details": {"candidate": "o/a", "proven": ["x"], "unknown": [], "violated": []}}
    judge["details"]["exclusions_unknown"] = []
    candidate = empty_candidate("o/a", "https://github.com/o/a") | {"evidence": [entry]}
    result = {"query": "q", "candidates": [candidate], "registry_matches": [], "judge": judge}
    result |= {"sources_checked": ["hn"], "unavailable": {}, "not_applicable": {}}
    table = render.table(result, [])
    assert 'Evidence for o/a:\n- met: x: "a \\| b\\[2J" (readme)' in table


def _directed(kind, text, state, quote):
    condition, check = {"kind": kind, "text": text}, {"s": state, "q": quote}
    return evidence.directed(condition, check, evidence.tokens(quote + ". More text."), "o/tool")


def test_a_negation_in_another_clause_is_no_proof_of_absence():
    electron, database = "built with Electron", "needs a database"
    assert not _directed("must_not", electron, "met", "Not yet on Windows; built with Electron")
    far = "works without setting up any kind of external database"
    assert _directed("must_not", database, "met", far)  # the same clause: far away still counts


def test_conditions_with_short_words_only_can_be_proven_and_violated():
    assert _directed("must_not", "requires GPU", "violated", "This tool requires a GPU")
    assert _directed("must_not", "uses S3", "met", "It works without S3 or other clouds")
    assert not _directed("must_not", "requires GPU", "violated", "This tool requires a CPU")
    assert evidence.meaningful("runs on the Mac") == ["mac"]
    assert evidence.meaningful("works offline on a Mac") == ["works", "offline"]


def test_a_suspected_exclusion_is_an_open_point_in_the_order():
    """An established tool that may break an exclusion does not pass a fitting, unused one."""
    texts = (("job", "linter"), ("must_not", "written in Python"))
    conditions = [{"kind": kind, "text": text, "origin": "stated"} for kind, text in texts]
    used = {"name": "o/used", "stars": 5000, "last_push": "2026-12-01"}
    clean = used | {"name": "o/clean"}
    labels = {"o/used": ("job_proven", 1), "o/clean": ("job_proven", 1)}
    states = {"o/used": {1: "met", 2: evidence.SUSPECT}, "o/clean": {1: "met", 2: "unknown"}}
    result = {"candidates": [used, clean], "sources_checked": ["hn"], "unavailable": {}}
    context = verdict.Context([(1, used), (2, clean)], conditions, date(2026, 12, 17))
    verdict.conclude(result, context, verdict.Judgment(labels, states), [])
    assert [c["name"] for c in result["candidates"]] == ["o/clean", "o/used"]


def test_a_date_that_is_none_does_not_lose_the_verdict():
    today = date(2026, 12, 17)
    for created in ("invalid", "2026-00-00", None, 5):
        assert verdict.risks({"name": "o/x", "created": created}, today) == []


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("encrypt", "encrypted", True),
        ("telemetry", "telemetric", True),  # the shorter word without its last two letters
        ("container", "contained", True),
        ("container", "continuous", False),
        ("mac", "macos", False),  # too short for a stem
        ("mac", "mac", True),
    ],
)
def test_two_words_share_a_stem_up_to_two_letters_of_the_shorter_one(left, right, same):
    assert evidence.same_stem(left, right) is evidence.same_stem(right, left) is same


def test_a_heading_for_a_way_without_docker_proves_the_exclusion():
    """Uptime Kuma: "Non-Docker" stands in its README, and the condition stayed open."""
    conditions = [
        {"kind": "job", "text": "monitor uptime", "origin": "stated"},
        {"kind": "must_not", "text": "requires Docker", "origin": "stated"},
    ]
    tool = factories.candidate("o/a", ways_without={"docker": "Non-Docker"})
    states = judging.proven(tool, conditions, [])
    assert states[2] == "met"
    (entry,) = proof.of(tool, conditions, [], states)
    assert (entry["quote"], entry["source"]) == ("Non-Docker", "readme")
    assert judging.proven(factories.candidate("o/a"), conditions, [])[2] == "unknown"


def test_an_example_of_the_readers_own_code_is_not_the_tools_ability():
    """stamina: "honours Retry-After" was met by an example in which the caller reads the header."""
    row = factories.candidate("o/a", judge_readme="Return the wait time from your own hook.")
    condition = {"kind": "must", "text": "honours Retry-After", "origin": "stated"}
    said = {"c": 1, "s": "unknown", "q": "wait time from your own hook"}
    assert proof.own_code(row, [condition], [said], {1: "unknown"}) == ["honours Retry-After"]
    assert proof.own_code(row, [condition], [said | {"q": ""}], {1: "unknown"}) == []
    assert proof.own_code(row, [condition], [said | {"q": "not in it"}], {1: "unknown"}) == []


def test_an_open_exclusion_names_the_databases_of_the_text():
    row = {"judge_readme": "Needs MySQL 8, PostgreSQL 12 or MSSQL."}
    note = github_facts.dependency_note("not: requires MongoDB", row)
    assert note == " (its text names PostgreSQL, MySQL, MSSQL)"
    assert github_facts.dependency_note("not: requires Java", row) == ""
    assert github_facts.dependency_note("not: requires MySQL", row) == ""
