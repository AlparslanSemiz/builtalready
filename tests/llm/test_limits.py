"""A full family is checked again once an hour (no network, no model; fake clock and askers):
providers sometimes lift a limit long before the end they announced. The disk marker is the
truth; a probe lifts only the marker it claimed; a cached answer is not a probe."""

import json
from concurrent import futures

import pytest

from builtalready.infra import paths
from builtalready.llm import calls, codex_cli, expansion, limits, reset_time, routing, web_search

HOUR = 3600  # `limits.RECHECK_S`
FOUR_DAYS = "You've hit your usage limit. Try again in 4 days."


@pytest.fixture
def clock(monkeypatch):
    """The markers' clock, moved by hand."""
    time_ = [1_800_000_000.0]
    monkeypatch.setattr(limits, "now", lambda: time_[0])
    return time_


def end():
    """End of Codex's current marker."""
    current = limits.current("codex")
    assert current is not None
    return current.end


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
    end_ = end()
    assert limits.claim("codex") == (None, (end_, clock[0]))  # the probe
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
    assert limits.current("codex") == (clock[0] + 2 * 86400, clock[0])
    assert marker() == {"end": clock[0] + 2 * 86400, "checked": clock[0]}


def test_a_probe_that_fails_otherwise_keeps_the_marker_for_another_hour(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    end_ = end()
    clock[0] += HOUR

    def answer(family):
        if family == "codex":
            raise expansion.ModelUnavailable("time box used up")
        return family

    called = []
    assert ask(called, answer) == "claude" and called == ["codex", "claude"]
    assert marker() == {"end": end_, "checked": clock[0]}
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
    free, line = routing.who("suggestion")  # it will be asked, and the limit is still shown
    assert free == ["codex", "claude"] and line.endswith(", the next call checks again")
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
    assert limits.claim("codex") == (None, None)


@pytest.mark.parametrize("paired", [False, True])
def test_a_cached_web_answer_does_not_lift_the_marker(clock, monkeypatch, paired):
    monkeypatch.setitem(web_search.ASKERS, "codex", lambda *_: {"candidates": []})
    web_search.ask("codex", "need", 5)  # cached
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    end_ = end()
    clock[0] += HOUR
    monkeypatch.setitem(web_search.ASKERS, "codex", lambda *_: pytest.fail("codex asked"))
    monkeypatch.setitem(web_search.ASKERS, "claude", lambda *_: {"candidates": []})
    ready, _ = web_search._call(("codex", "claude"), "need", paired)
    assert ready["codex"][1]["cache"] is True
    assert marker() == {"end": end_, "checked": clock[0]}  # still full; this hour's probe used


def test_paired_uses_a_call_done_just_after_the_wait_and_its_probe_lifts(clock, monkeypatch):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    clock[0] += HOUR

    def no_wait(pending, ready, deadline):  # the wait ends before any call is harvested
        futures.wait(pending)
        yield from ()

    monkeypatch.setattr(routing, "_wait", no_wait)
    ready, failed = routing.paired(("codex", "claude"), str, expansion.ModelUnavailable)
    assert ready == {"codex": "codex", "claude": "claude"} and not failed and marker() is None


def test_another_run_lifting_the_marker_frees_the_family_at_once(clock):
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    (paths.cache_dir() / "family" / "codex.json").unlink()  # another run's probe answered
    assert limits.claim("codex") == (None, None) and limits.limit_note("codex") is None


def test_a_marker_that_cannot_be_written_stays_in_the_process_and_is_probed(clock, monkeypatch):
    monkeypatch.setattr(limits.disk_cache, "write", lambda *_: "could not write the cache")
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    assert marker() is None and limits.claim("codex")[0] is not None
    clock[0] += HOUR
    note, probe = limits.claim("codex")
    assert note is None and probe is not None  # not forgotten: probed
    assert limits.claim("codex")[0] is not None  # and only once
    limits.lift("codex", probe)
    assert limits.current("codex") is None and not limits.FULL


def test_a_late_probe_answer_does_not_lift_a_fresh_marker(clock):
    limits.reason_of("codex", "codex 1: You've hit your usage limit. Try again in 2 hours.")
    clock[0] += HOUR
    probe = limits.claim("codex")[1]
    assert probe is not None
    clock[0] += HOUR + 60  # the old limit ended; another call hits a fresh one
    limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
    fresh = marker()
    limits.lift("codex", probe)  # the old probe answers only now
    assert marker() == fresh and limits.is_skipped("codex")


def test_words_of_the_model_in_a_schema_error_do_not_mark_the_family_full(clock):
    """The error quotes the answer: a long query about rate limiting is no usage limit."""
    runner = calls.codex_runner("suggestion")
    problems = runner.validate({"queries": ["rate limiter middleware " * 10], "names": []})
    assert "rate limiter" in str(problems)
    message = f"{codex_cli.OFF_SCHEMA}: {problems}"
    assert limits.reason_of("codex", message) == codex_cli.OFF_SCHEMA and marker() is None


@pytest.mark.parametrize("move", ["broken", "clock set back"])
def test_a_check_time_in_the_future_is_due_at_once(clock, move):
    if move == "broken":
        path = paths.cache_dir() / "family" / "codex.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"end": clock[0] + 3 * 86400, "checked": 1e300}))
    else:
        limits.reason_of("codex", f"codex 1: {FOUR_DAYS}")
        clock[0] -= 2 * HOUR
    note, probe = limits.claim("codex")
    assert note is None and probe is not None and probe.checked == clock[0]


def test_a_late_probe_answer_does_not_lift_a_fresh_marker_with_the_same_end(clock):
    message = f"codex 1: usage limit reached|{int(clock[0]) + 2 * 86400}"
    limits.reason_of("codex", message)
    clock[0] += HOUR
    probe = limits.claim("codex")[1]
    assert probe is not None
    clock[0] += 60
    limits.reason_of("codex", message)  # the provider reports the same reset again
    fresh = marker()
    limits.lift("codex", probe)
    assert fresh and fresh["end"] == probe.end and marker() == fresh


def test_a_named_time_zone_is_known_on_every_system():
    """Windows has no time zone names of its own; without `tzdata` the zone was silently ignored."""
    assert str(reset_time._zone("Europe/Istanbul")) == "Europe/Istanbul"
