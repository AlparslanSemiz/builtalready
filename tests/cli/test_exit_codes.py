"""What the search command says and returns: exit 0 for a complete result, 3 for an incomplete one,
2 for wrong input, and the help text that explains them."""

import json
import time
import unicodedata

import pytest

from builtalready.cli import find
from builtalready.infra import net
from builtalready.infra.net import Unavailable
from builtalready.llm import expansion
from builtalready.search import one_query, pipeline
from builtalready.sources import remote_search
from builtalready.sources.github import github_allowance
from tests.conftest import stops

QUOTA = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"

QUERY = "markdown link checker"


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

    monkeypatch.setattr(remote_search, "github", github)
    monkeypatch.setattr(remote_search, "fetch", fetch or absent)


def _fetch_hn(url, *_a, **_k):
    if url.startswith("https://hn.algolia.com/"):
        hit = {"title": "markdown link checker", "url": "https://github.com/o/hn", "points": 3}
        return json.dumps({"hits": [hit]})
    raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))


def test_an_exhausted_allowance_gives_one_incomplete_line_and_exit_3(monkeypatch, capsys):
    def github(path, param=None, raw=False):
        if path.startswith("search/"):
            items = [{"full_name": "o/good", "stargazers_count": 5, "description": "link checker"}]
            return json.dumps({"items": items})
        if path == "rate_limit":
            return json.dumps({"resources": {"core": {"remaining": 0, "reset": 1797433035}}})
        raise Unavailable(QUOTA, None, net.Http(403, {}, QUOTA))

    monkeypatch.setattr(github_allowance, "STATE", {"remaining": None, "reset": None})
    for module in (remote_search, github_allowance):
        monkeypatch.setattr(module, "github", github)
    hn = {"title": "markdown link checker", "url": "https://github.com/o/hn", "points": 3}
    monkeypatch.setattr(remote_search, "fetch", lambda *a, **k: json.dumps({"hits": [hn]}))
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))
    with pytest.raises(SystemExit) as exit_info:
        find.main(["markdown link checker"])
    assert exit_info.value.code == 3
    out = capsys.readouterr().out
    hour = time.strftime("%H:%M", time.localtime(1797433035))
    assert out.startswith(f"INCOMPLETE RESULT: GitHub allowance used up, resets at {hour}")
    assert "rate limit" not in out, out  # no "unavailable" line per candidate


def test_a_github_failure_makes_the_result_incomplete_on_top_in_json_and_exit_code_3(
    monkeypatch, capsys
):
    fake_network(monkeypatch, _fetch_hn)

    def broken(path, param=None, raw=False):
        raise Unavailable("HTTP Error 503: Service Unavailable")

    monkeypatch.setattr(remote_search, "github", broken)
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


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["!!!"], "no search term"),
        (["the for a"], "no search term"),
        (["a" * 1001], "at most 1000 characters"),
        ([], "say what you need"),
        (["   "], "say what you need"),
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
        and error.startswith("builtalready: error: ")
        and error.endswith("\nfor help: builtalready --help\n")
        and not any(unicodedata.category(k) in {"Cc", "Cf"} for k in error.replace("\n", ""))
    )


def test_help_shows_a_sample_the_term_limit_and_the_exit_codes(capsys):
    with pytest.raises(SystemExit):
        find.main(["--help"])
    help_ = capsys.readouterr().out
    assert 'builtalready "markdown link checker"' in help_
    assert "With two or more search terms a model is asked too" in help_ and "status " in help_
    assert "A query that is not in English needs the model" in help_ and "130 interrupted" in help_
    assert expansion.MODEL_MIN_TERMS == 2  # the same limit as in the help


def test_a_deep_search_says_at_the_start_that_no_model_can_judge(monkeypatch, capsys):
    monkeypatch.delenv("BUILTALREADY_NO_MODEL")
    monkeypatch.setattr(find.routing, "who", lambda _step: ([], "codex: usage limit reached"))

    def stopped(*_a, **_k):
        raise SystemExit(7)  # the warning comes before the scan

    monkeypatch.setattr(pipeline, "scan", stopped)
    with pytest.raises(SystemExit):
        find.main([QUERY, "--deep"])
    error = capsys.readouterr().err
    assert "builtalready: no verdict possible now, codex: usage limit reached" in error


def test_defaults_of_a_config_file_that_break_a_limit_are_a_usage_error(
    monkeypatch, tmp_path, capsys
):
    config = tmp_path / "config.toml"
    config.write_text('must = ["offline"]\n', encoding="utf-8")
    monkeypatch.setenv("BUILTALREADY_CONFIG", str(config))

    def too_many(*_a):
        raise ValueError("must: at most 8")

    monkeypatch.setattr(find.need_spec, "with_defaults", too_many)
    with stops(capsys, "error: must: at most 8"):
        find.main([QUERY, "--deep"])
