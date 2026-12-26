"""Robustness tests (the runtime breakers; the network is fake): the error of one source or of one
item does not stop the run, an incomplete result says so, processes and quota."""

import email.message
import json
import socket
import subprocess
import time
import unicodedata
import urllib.error

import pytest

from builtalready.cli import find
from builtalready.core import candidate_rows, word_match
from builtalready.infra import concurrency, github_quota, net, progress
from builtalready.infra.net import Unavailable
from builtalready.llm import expansion
from builtalready.search import one_query, pipeline, scoring
from builtalready.sources import enrich, remote_search
from tests.conftest import SOURCES

QUERY = "markdown link checker"


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    def forbidden(*_a, **_k):
        raise AssertionError("real network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "missing.db"))
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))


def _repo(name, **extra):
    return {
        "full_name": name,
        "stargazers_count": 50,
        "description": "markdown link checker",
    } | extra


def fake_network(monkeypatch, fetch=None, items=None):
    """GitHub search returns `items`, every other GitHub read gives 404; HTTPS `fetch` (404 if
    none is given)."""

    def github(path, param=None, raw=False):
        if path.startswith("search/"):
            return json.dumps({"items": items if items is not None else [_repo("o/good")]})
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    def absent(url, *_a, **_k):
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    for module in (one_query, remote_search):
        monkeypatch.setattr(module, "github", github)
    monkeypatch.setattr(remote_search, "fetch", fetch or absent)


def test_a_lone_surrogate_in_json_is_replaced():
    r"""JSON can carry "\ud800", UTF-8 cannot: the text went on into prompts and files."""
    assert net.read_json(r'{"a": "x\ud800y", "b": "\ud83d\ude00"}') == {
        "a": "x?y",
        "b": "\U0001f600",
    }


def test_deeply_nested_json_drops_the_source_not_the_run(monkeypatch):
    with pytest.raises(Unavailable, match="JSON"):
        net.read_json("[" * 100_000)

    def fetch(url, *_a, **_k):
        if url.startswith("https://hn.algolia.com/"):
            return "[" * 100_000
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    fake_network(monkeypatch, fetch)
    result = pipeline.scan(QUERY, model=False)
    assert "JSON" in result["unavailable"]["hn"] and "github-search" in result["sources_checked"]
    assert [a["name"] for a in result["candidates"]] == ["o/good"]


def test_an_unexpected_error_of_a_source_becomes_an_internal_error_note(monkeypatch):
    fake_network(monkeypatch)

    def broken(_query):
        return 1 // 0

    monkeypatch.setattr(remote_search, "search_hn", broken)
    result = pipeline.scan(QUERY, model=False)
    assert result["unavailable"]["hn"] == "internal error: ZeroDivisionError"
    assert [a["name"] for a in result["candidates"]] == ["o/good"]


def test_an_unexpected_error_of_enrichment_is_noted_per_candidate(monkeypatch):
    def read_github(path, *_a, **_k):
        if path == "repos/o/a":
            raise IndexError("x")
        return json.dumps(_repo(path.removeprefix("repos/")))

    monkeypatch.setattr(remote_search, "read_github", read_github)
    candidates = {
        name: candidate_rows.empty_candidate(name, f"https://github.com/{name}")
        for name in ("o/a", "o/b")
    }
    unavailable: dict[str, str] = {}
    enrich.enrich_all(candidates, unavailable)
    assert (
        unavailable == {"repos/o/a": "internal error: IndexError"}
        and candidates["o/b"]["stars"] == 50
    )


def test_the_list_survives_a_crash_of_the_judge_or_of_the_package_check(monkeypatch):
    """Seen in a real run: a candidate without a repository broke the second look, and with it
    the whole search."""

    def crash(*_a, **_k):
        raise ValueError("not enough values to unpack")

    fake_network(monkeypatch)
    monkeypatch.setattr(pipeline.own_registry, "load", lambda: SOURCES)
    monkeypatch.setattr(pipeline.need_spec, "is_enabled", lambda *_: True)
    monkeypatch.setattr(pipeline.judge, "evaluate", crash)
    monkeypatch.setattr(scoring.package_names, "add", crash)
    suggestion = {"queries": [], "names": []}
    s = pipeline.scan(QUERY, model=suggestion)
    assert s["candidates"][0]["name"] == "o/good" and s["judge"]["verdict"] is None
    assert s["incomplete"] and "not enough values" in s["incomplete_reasons"][0]
    assert s["unavailable"]["packages/names"] == "not enough values to unpack"


def test_a_broken_item_drops_only_itself(monkeypatch):
    items = [
        _repo("o/one"),
        _repo("o/odd", pushed_at=12345, stargazers_count="many", topics="x", description=5),
        {"full_name": "../../x"},
        "text",
        _repo("o/two"),
    ]
    fake_network(monkeypatch, items=items)
    candidates, errors = remote_search.search_github(QUERY)
    name = {a["name"]: a for a in candidates}
    assert set(name) == {"o/one", "o/odd", "o/two"}  # good items stay, the page gets a note
    assert errors and all(h.endswith(": 2 malformed items") for h in errors)
    odd = name["o/odd"]
    assert (odd["stars"], odd["last_push"], odd["topics"], odd["description"]) == (
        "?",
        "?",
        [],
        "?",
    )
    assert name["o/two"]["rrf"] > 0  # the next item did not drop


def test_a_variant_with_only_broken_items_is_unavailable(monkeypatch):
    fake_network(monkeypatch, items=[{}, {"full_name": 3}])
    with pytest.raises(Unavailable, match="malformed items"):
        remote_search.search_github(QUERY)


def test_a_host_that_drips_bytes_is_cut_by_the_total_request_time(monkeypatch):
    """The socket timeout covers one read; a body that sends one byte every 50 ms is cut by the
    total time (measured: a 90 s drip kept a run for 150 s)."""

    class Drip:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, _n):
            time.sleep(0.05)
            return b"x"

    monkeypatch.setattr(net, "REQUEST_TIMEOUT", 0.3)
    monkeypatch.setattr(net.OPENER, "open", lambda *_a, **_k: Drip())
    head = time.monotonic()
    with pytest.raises(Unavailable, match="timed out"):
        net.fetch("https://hn.algolia.com/api/v1/search", max_=1024)
    assert time.monotonic() - head < 2.5


def _fetch_hn(url, *_a, **_k):
    if url.startswith("https://hn.algolia.com/"):
        hit = {"title": "markdown link checker", "url": "https://github.com/o/hn", "points": 3}
        return json.dumps({"hits": [hit]})
    raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))


def test_a_github_failure_makes_the_result_incomplete_on_top_in_json_and_exit_code_3(
    monkeypatch, capsys
):
    fake_network(monkeypatch, _fetch_hn)

    def broken(path, param=None, raw=False):
        raise Unavailable("HTTP Error 503: Service Unavailable")

    for module in (one_query, remote_search):
        monkeypatch.setattr(module, "github", broken)
    with pytest.raises(SystemExit) as exit_info:
        find.main([QUERY])
    assert exit_info.value.code == find.INCOMPLETE_EXIT == 3
    output = capsys.readouterr()
    assert (
        output.out.startswith("INCOMPLETE RESULT: github-search unavailable")
        and "o/hn" in output.out
    )
    with pytest.raises(SystemExit):
        find.main([QUERY, "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["incomplete"] is True
    assert data["incomplete_reasons"] == ["github-search unavailable"]


def test_a_complete_result_is_not_incomplete_and_exits_with_0(monkeypatch, capsys):
    fake_network(monkeypatch, _fetch_hn)
    find.main([QUERY, "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["incomplete"] is False and data["incomplete_reasons"] == []


SENTENCE = "I need a command line tool that checks markdown files for broken links in docs"


def test_a_failed_requested_model_path_is_incomplete_but_not_when_turned_off(monkeypatch):
    fake_network(monkeypatch)

    def failed(*_a, **_k):
        raise pipeline.expansion.ModelUnavailable("codex 1")

    monkeypatch.setattr(pipeline.expansion, "suggest", failed)
    result = pipeline.scan(SENTENCE)
    assert result["incomplete"] and "model unavailable: codex 1" in result["incomplete_reasons"]
    # --no-model is a choice, not incompleteness
    assert not pipeline.scan(SENTENCE, model=False)["incomplete"]


def test_without_candidates_an_unavailable_source_makes_the_result_incomplete(monkeypatch):
    fake_network(monkeypatch, items=[])
    result = pipeline.scan(QUERY, model=False)
    assert not result["candidates"] and "hn unavailable" in result["incomplete_reasons"]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["!!!"], "no search term"),
        (["the for a"], "no search term"),
        (["a" * 1001], "at most 1000 characters"),
        ([], "exactly one"),
        (["   "], "exactly one"),
        ([QUERY, "--area", "noarea"], "unknown area"),
        (["--json no such option"], "a query cannot start with '--'"),
        ([QUERY, "--area", "\x1b]52;c;eA==\x07\u202earea"], "unknown area: ]52;c;eA==area "),
        ([QUERY, "--bad\x1b]52;c;eA==\x07"], "unrecognized arguments: --bad]52;c;eA=="),  # X11
        ([QUERY, "extra\x1b[31m"], "in quotes: markdown link checker extra[31m"),
    ],
)
def test_command_rejects_bad_input(argv, message, capsys):
    """The error message reflects the user text sanitized (no control or format characters),
    and so does the own message of argparse (unknown option)."""
    with pytest.raises(SystemExit) as exit_info:
        find.main(argv)
    error = capsys.readouterr().err
    assert (
        exit_info.value.code == 2
        and message in error
        and not any(unicodedata.category(k) in {"Cc", "Cf"} for k in error.replace("\n", ""))
    )


def test_words_are_unique_and_ordered():
    assert word_match.words("lint Markdown lint docs markdown") == ["lint", "markdown", "docs"]


def test_ctrl_c_prints_no_traceback_kills_the_children_and_exits_with_130(monkeypatch, capsys):
    killed, exit_info = [], []

    def interrupted(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "scan", interrupted)
    monkeypatch.setattr(find, "kill_children", lambda: killed.append(1))
    monkeypatch.setattr(find.os, "_exit", exit_info.append)
    find.main([QUERY])
    assert exit_info == [130] and killed == [1]
    error = capsys.readouterr().err
    assert "interrupted" in error and "Traceback" not in error


def test_pool_cancels_pending_jobs_on_interrupt_and_does_not_wait():
    starting = []

    def slow(n):
        starting.append(n)
        time.sleep(1)

    head, futures = time.monotonic(), []
    with pytest.raises(KeyboardInterrupt), concurrency.pool(1) as pool:
        futures = [pool.submit(slow, n) for n in range(5)]
        raise KeyboardInterrupt
    assert time.monotonic() - head < 0.5 and all(g.cancelled() for g in futures[1:])


def test_model_time_box_is_at_most_60_s_and_progress_shows_while_waiting(monkeypatch, capsys):
    assert pipeline.expansion.DEFAULT_TIMEOUT <= 60
    monkeypatch.setattr(pipeline.expansion, "WAIT_INTERVAL", 0.05)
    monkeypatch.setitem(progress.PROGRESS, "head", time.monotonic())

    def slow_ask(_prompt):
        time.sleep(0.3)
        raise pipeline.expansion.ModelUnavailable("time box used up (60 s)")

    monkeypatch.setattr(pipeline.expansion, "suggest", lambda s, ask: slow_ask(s))
    result = pipeline.expansion.expand(
        SENTENCE, lambda q: {"candidates": [], "unavailable": {}, "model": ""}
    )
    assert "model unavailable" in result["model"]
    assert capsys.readouterr().err.count("waiting for the model") >= 2  # a heartbeat every time


def _quota_network(monkeypatch, error):
    call, sleep = [], []

    def fetch(url, headers=None, permission=None):
        call.append(url)
        if len(call) == 1:
            raise error
        return "{}"

    monkeypatch.setattr(net, "is_installed", lambda: False)
    monkeypatch.setattr(net, "fetch", fetch)
    monkeypatch.setattr(net.time, "sleep", sleep.append)
    return call, sleep


def test_429_waits_the_retry_after_time_and_warns_on_stderr_before_waiting(monkeypatch, capsys):
    call, sleep = _quota_network(
        monkeypatch, Unavailable("HTTP Error 429: Too Many Requests", 7, net.Http(429))
    )
    assert net.github("repos/o/r") == "{}" and len(call) == 2 and sleep == [7]
    assert "GitHub quota: 7 s wait" in capsys.readouterr().err


def test_secondary_quota_is_retried_and_retry_after_is_capped(monkeypatch):
    message = "You have exceeded a secondary rate limit"
    error = Unavailable(f"HTTP Error 403: {message}", 600, net.Http(403, {}, message))
    _, sleep = _quota_network(monkeypatch, error)
    assert net.github("repos/o/r/readme", raw=True) == "{}" and sleep == [github_quota.QUOTA_CAP]
    _, sleep = _quota_network(
        monkeypatch, Unavailable("HTTP Error 404: Not Found", None, net.Http(404))
    )
    with pytest.raises(Unavailable):
        net.github("repos/o/r")
    assert sleep == []


def test_retry_after_is_read_from_the_header_of_the_http_error(monkeypatch):
    headers = email.message.Message()
    headers["Retry-After"] = "12"
    error = urllib.error.HTTPError("https://x.invalid", 429, "Too Many", headers, None)

    def quota(*_a, **_k):
        raise error

    monkeypatch.setattr(net.OPENER, "open", quota)
    with pytest.raises(Unavailable) as caught:
        net.fetch("https://api.github.com/repos/o/r")
    assert caught.value.wait == 12.0 and net._retry_after(OSError("x")) is None


def test_gh_error_message_starts_with_the_reason(monkeypatch):
    def timeout(*_a, **_k):
        raise subprocess.TimeoutExpired(["gh", "api", "-X", "GET", "x" * 300], 20)

    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(net, "gh", timeout)
    with pytest.raises(Unavailable) as error:
        net.github("repos/o/r")
    assert str(error.value).startswith(f"timeout ({net.DEFAULT_TIMEOUT} s) (gh api repos/o/r)")


def test_help_shows_a_sample_the_term_limit_and_the_exit_codes(capsys):
    with pytest.raises(SystemExit):
        find.main(["--help"])
    help_ = capsys.readouterr().out
    assert 'builtalready "markdown link checker"' in help_
    assert "with two or more terms a model is asked too" in help_ and "status " in help_
    assert "A query that is not in English needs the model" in help_ and "130 interrupted" in help_
    assert expansion.MODEL_MIN_TERMS == 2  # the same limit as in the help
