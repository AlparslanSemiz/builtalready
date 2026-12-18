"""A full family is checked again once an hour (no network, no model; fake clock and askers):
providers sometimes lift a limit long before the end they announced."""

import json

import pytest

from builtalready.infra import paths
from builtalready.llm import expansion, limits, routing

HOUR = 3600  # `limits.RECHECK_S`
FOUR_DAYS = "You've hit your usage limit. Try again in 4 days."


@pytest.fixture
def clock(monkeypatch):
    """The markers' clock, moved by hand."""
    time_ = [1_800_000_000.0]
    monkeypatch.setattr(limits, "now", lambda: time_[0])
    return time_


def marker():
    path = paths.cache_dir() / "family" / "codex.json"
    return json.loads(path.read_text()) if path.exists() else None


def ask(called, answer=lambda family: family):
    """`routing.attempt` over Codex then Claude; the families called are recorded."""

    def invoke(family):
        called.append(family)
        return answer(family)

    return routing.attempt(("codex", "claude"), invoke, expansion.ModelUnavailable)[1]


def test_a_full_family_is_skipped_then_probed_once_an_hour(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    called = []
    clock[0] += HOUR - 1
    assert ask(called) == "claude" and called == ["claude"]  # inside the hour: skipped
    clock[0] += 1
    assert limits.claim("codex") == (None, True)  # the probe
    assert limits.claim("codex")[0] is not None  # a second caller at the same moment: skipped
    assert (marker() or {}).get("checked") == clock[0]  # other runs see the claim


def test_a_probe_that_answers_lifts_the_marker(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    clock[0] += HOUR
    called = []
    assert ask(called) == "codex" and called == ["codex"]
    assert "codex" not in limits.FULL and marker() is None
    assert ask(called) == "codex" and limits.limit_note("codex") is None


def test_a_probe_at_the_limit_again_marks_the_new_end(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    clock[0] += HOUR

    def answer(family):
        if family == "codex":
            message = "codex 1: You've hit your usage limit. Try again in 2 days."
            raise expansion.ModelUnavailable(limits.reason_of("codex", message))
        return family

    called = []
    assert ask(called, answer) == "claude" and called == ["codex", "claude"]
    assert limits.FULL["codex"] == (clock[0] + 2 * 86400, clock[0])
    assert marker() == {"end": clock[0] + 2 * 86400, "checked": clock[0]}


def test_a_probe_that_fails_otherwise_keeps_the_marker_for_another_hour(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    end = limits.FULL["codex"].end
    clock[0] += HOUR

    def answer(family):
        if family == "codex":
            raise expansion.ModelUnavailable("time box used up")
        return family

    called = []
    assert ask(called, answer) == "claude" and called == ["codex", "claude"]
    assert marker() == {"end": end, "checked": clock[0]}
    clock[0] += HOUR - 1
    assert ask(called, answer) == "claude" and called[2:] == ["claude"]  # no second probe
    clock[0] += 1
    assert ask(called, answer) == "claude" and called[3:] == ["codex", "claude"]


def test_an_old_marker_without_a_check_time_is_probed_at_once(clock):
    path = paths.cache_dir() / "family" / "codex.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"end": clock[0] + 3 * 86400}))
    called = []
    assert ask(called) == "codex" and called == ["codex"] and marker() is None


def test_who_does_not_use_up_the_probe(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    clock[0] += HOUR
    assert routing.who("suggestion")[0] == ["codex", "claude"]  # it will be asked
    assert routing.who("suggestion")[0] == ["codex", "claude"]
    called = []
    assert ask(called) == "codex" and called == ["codex"]


def test_a_limit_shorter_than_an_hour_is_never_probed(clock):
    limits.reason_of("codex", "codex 1: You've hit your usage limit. Try again in 20 minutes.")
    called = []
    for _ in range(19):
        clock[0] += 60
        assert ask(called) == "claude"
    assert called == ["claude"] * 19
    clock[0] += 2 * 60  # past the end: free, not a probe
    assert limits.claim("codex") == (None, False)
