"""The GitHub allowance: a low one turns on the throttled mode, an exhausted one is told apart from
the secondary limit, and a search allowance that was waited for is not a gap."""

import json

import pytest

from builtalready.cli import find
from builtalready.core.failures import Side
from builtalready.infra import net
from builtalready.infra.net import Unavailable
from builtalready.search import pipeline
from builtalready.sources import remote_search
from builtalready.sources.github import github_allowance, github_batch

# conftest turns this off; the test of its own calls the real function
ENABLE_SPEEDUPS = find._enable_speedups


QUOTA = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"


SEARCH_ALLOWANCE = Unavailable("API rate limit exceeded", None, net.Http(403, {}, "rate limit"))


def test_enabling_speedups_reads_the_allowance_and_prints_one_line_when_throttled(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", None)
    monkeypatch.setattr(github_allowance, "STATE", {"remaining": None, "reset": None})
    remaining = {"remaining": 4000}

    def ratio(*_a, **_k):
        return json.dumps(
            {"resources": {"core": {"remaining": remaining["remaining"], "reset": 0}}}
        )

    monkeypatch.setattr(github_allowance, "github", ratio)
    ENABLE_SPEEDUPS()
    assert github_batch.PERSISTENT["dir"] == tmp_path / "builtalready/cache" / "github-repos"
    assert not github_allowance.is_throttled() and not capsys.readouterr().err
    remaining["remaining"] = 499
    ENABLE_SPEEDUPS()
    assert github_allowance.is_throttled() and capsys.readouterr().err.count("throttled mode") == 1
    monkeypatch.setattr(github_allowance, "github", lambda *a, **k: "broken")
    github_allowance.read()
    assert not github_allowance.is_throttled()  # an allowance that cannot be read does not throttle


def test_a_slow_gh_holds_up_the_start_for_a_few_seconds_only(monkeypatch):
    limits = []
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(net, "gh", lambda *_args, timeout: limits.append(timeout) or "{}")
    monkeypatch.setattr(github_allowance, "STATE", {"remaining": None, "reset": None})
    github_allowance.read()
    net.github("repos/o/a")
    assert limits == [github_allowance.READ_MAX, net.DEFAULT_TIMEOUT]


def test_a_secondary_limit_or_another_error_does_not_count_as_an_exhausted_allowance():
    assert github_allowance.is_exhausted(QUOTA) and not github_allowance.is_exhausted(
        "You have exceeded a secondary rate limit"
    )
    result = {"unavailable": {Side("repos", "o/a"): "HTTP 503"}}
    github_allowance.collapse_exhausted_notes(result)
    assert result == {"unavailable": {Side("repos", "o/a"): "HTTP 503"}}


def test_the_note_of_the_search_allowance_stays_next_to_the_one_reason(monkeypatch):
    """The search allowance is another one: it is back in a minute, not at the hour named."""
    monkeypatch.setattr(github_allowance, "STATE", {"remaining": 0, "reset": 0})
    result = {
        "unavailable": {
            "github-search": QUOTA,
            Side("repos", "o/a"): QUOTA,
            Side("repos", "o/b"): QUOTA,
        }
    }
    github_allowance.collapse_exhausted_notes(result)
    assert result["unavailable"] == {"github-search": QUOTA}
    assert len(result["extra_incomplete"]) == 1


@pytest.mark.parametrize(("drop", "missing"), [(1, False), (9, True)])
def test_a_search_allowance_that_is_waited_for_is_not_a_gap_and_a_skipped_one_is(
    empty_network, monkeypatch, drop, missing
):
    counter: dict[str, int] = {}

    def github(path, param=None, raw=False):
        if path.startswith("search/"):
            q = repr(sorted((param or {}).items()))
            counter[q] = counter.get(q, 0) + 1
            if counter[q] <= drop:
                raise SEARCH_ALLOWANCE
        return json.dumps({"items": [{"full_name": "o/disk", "stargazers_count": 5}]})

    monkeypatch.setattr(remote_search, "github", github)
    result = pipeline.scan("disk usage", model=False)
    assert result["incomplete"] is missing
    skipped = [a for a in result["searches"]["skipped"] if a.endswith(" · allowance")]
    assert bool(skipped) is missing and set(counter.values()) == {min(drop, 1) + 1}
