"""What fails in a part of a search stays the failure of that part."""

from concurrent.futures import Future

import pytest

from builtalready.core import failures, result
from builtalready.core.install import ownership
from builtalready.core.judgment import verdict
from builtalready.llm import expansion
from builtalready.search import channels


def _done(value=None, error=None) -> Future:
    future: Future = Future()
    if error:
        future.set_exception(error)
    else:
        future.set_result(value)
    return future


def test_a_source_lost_by_one_model_query_is_not_lost_for_the_search():
    found = {"unavailable": {"hn": "HTTP 500", failures.Side("repos", "o/a"): "x"}}
    kept = expansion._own_failures(found, "pdf toolkit")["unavailable"]  # pyright: ignore[reportPrivateUsage]
    assert failures.labels(kept) == ["hn (pdf toolkit)", "repos/o/a"]
    breaks = verdict._breaks_coverage  # pyright: ignore[reportPrivateUsage]
    assert breaks("hn") and not breaks(failures.Part("hn", "q", "q"))
    assert breaks(failures.Part("github-search", "q", "q")) and not breaks("deps.dev")


def test_an_error_in_one_channel_leaves_the_others():
    notes = {}
    lists = channels.collect({"catalog": _done([]), "fresh": _done(error=OSError("disk"))}, notes)
    assert lists == {"catalog": []} and "failed: " in notes["channel fresh"]
    with pytest.raises(KeyboardInterrupt):
        channels.collect({"catalog": _done(error=KeyboardInterrupt())}, notes)


def test_a_failed_judge_is_named_next_to_an_incomplete_web_search():
    found = {
        "candidates": [{"name": "o/a"}],
        "unavailable": {},
        "web": {"incomplete": True, "note": "3 of 9 not checked"},
        "judge": {"verdict": None, "reason": "judge unavailable: limit"},
    }
    assert result.incomplete_reasons(found)[-1] == "judge unavailable: limit"
    result.note_no_model(found, "failed", "limit")
    assert "judge unavailable: limit" not in result.incomplete_reasons(found)  # the cause is there


def test_an_outdated_package_comes_last():
    package = {"manager": "go", "name": "github.com/o/a", "confirmed_by": "manifest"}
    old = {**package, "manager": "npm", "name": "a", "outdated": "2021-08-20"}
    names = ownership.names({"name": "o/a", "packages": [old, package]})
    assert [name.split(" ")[0] for name in names] == ["github.com/o/a", "a"]
