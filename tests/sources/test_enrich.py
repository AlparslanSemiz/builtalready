"""Today's names, measures and README intros of candidates (`sources.enrich`; the batched and the
single reads are fakes): a moved repo becomes one row, stale measures are renewed, a failed read
is a note, and a known value never gives way to an unknown one."""

import json

import pytest

from builtalready.core import candidate_rows
from builtalready.core.failures import Failures, Side
from builtalready.infra import disk_cache, net
from builtalready.infra.net import Unavailable
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_allowance, github_batch
from tests.fake_gh import fake_gh, node


def _candidate(name, *source, **extra):
    return (
        candidate_rows.empty_candidate(name, f"https://github.com/{name}")
        | {"sources": list(source)}
        | extra
    )


def test_a_moved_repo_becomes_one_row_and_a_stale_measure_is_refreshed(tmp_path, monkeypatch):
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    call = []
    fake_gh(
        monkeypatch,
        {
            "facebook/pyrefly": node("pyrefly-org/pyrefly"),
            "o/gone": None,
            "pyrefly-org/pyrefly": node("pyrefly-org/pyrefly"),
        },
        call,
    )
    result = {
        "candidates": [
            _candidate(
                "facebook/pyrefly",
                "catalog",
                stars=5,
                catalog_stale=True,
                usage_unread=False,
                last_release="2026-01-01",
                package=("old", "1"),
                monthly_downloads=3,
            ),
            _candidate("o/gone", "hn", stars=7),
            _candidate(
                "pyrefly-org/pyrefly",
                "web",
                "catalog",
                last_release="2026-12-18",
                package=("new", "2"),
                monthly_downloads=70,
            ),
        ],
        "web": {"candidates": [{"name": "facebook/pyrefly"}]},
        "name_guesses": {"given": [], "found": ["facebook/pyrefly", "o/gone"]},
        "channel_pool": ["facebook/pyrefly"],
        "channel_others": ["facebook/pyrefly"],
    }
    with disk_cache.run_scope():
        enrich.refresh(result)
    first, absent = result["candidates"]
    assert len(call) == 1 and first["name"] == "pyrefly-org/pyrefly"
    assert first["sources"] == ["catalog", "web"] and first["stars"] == 722
    assert first["last_release"] == "2026-12-18"  # the merged row's later date stays
    assert (first["package"][0], first["monthly_downloads"]) == ("new", 70)  # not the old name's
    assert "catalog_stale" not in first and absent["name"] == "o/gone" and absent["stars"] == 7
    assert result["web"]["candidates"][0]["name"] == "pyrefly-org/pyrefly"
    assert result["name_guesses"]["found"] == ["pyrefly-org/pyrefly", "o/gone"]
    assert result["channel_pool"] == result["channel_others"] == ["pyrefly-org/pyrefly"]


def test_a_go_module_whose_path_looks_like_a_repo_stays_and_is_not_asked(tmp_path, monkeypatch):
    """`modernc.org/sqlite` is not on GitHub: asked as a repository it would be "not found"."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    call = []
    fake_gh(monkeypatch, {"modernc.org/sqlite": None, "o/a": node("o/a")}, call)
    result = {"candidates": [_candidate("modernc.org/sqlite", "web"), _candidate("o/a", "hn")]}
    with disk_cache.run_scope():
        enrich.refresh(result)
    assert [candidate["name"] for candidate in result["candidates"]] == [
        "modernc.org/sqlite",
        "o/a",
    ]
    assert not result.get("not_found") and "modernc" not in str(call)


def test_the_release_date_is_the_later_of_the_package_and_the_github_release(tmp_path, monkeypatch):
    """github/spec-kit: a GitHub release but an old package; a package newer than the release or
    a repo without a release keeps the package date."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    released = {"latestRelease": {"publishedAt": "2026-12-15T10:00:00Z"}}
    nodes: dict[str, dict | None] = {"o/a": node("o/a", **released), "o/b": node("o/b", **released),
                                     "o/c": node("o/c")}  # fmt: skip
    fake_gh(monkeypatch, nodes, [])
    result = {"candidates": [_candidate("o/a", "hn", last_release="2026-06-17"),
                             _candidate("o/b", "hn", last_release="2026-12-18"),
                             _candidate("o/c", "hn", last_release="2026-06-17")]}  # fmt: skip
    with disk_cache.run_scope():
        enrich.refresh(result)
    dates = [candidate["last_release"] for candidate in result["candidates"]]
    assert dates == ["2026-12-15", "2026-12-18", "2026-06-17"]


def test_a_repo_github_answers_not_found_for_leaves_the_result_and_its_lists(tmp_path, monkeypatch):
    """Only the null node with its own NOT_FOUND error drops a candidate; a bare null node, a
    FORBIDDEN one and a NOT_FOUND inside the node (a fork's parent) do not. The next run knows it
    from disk ("missing", like a REST 404) without a request. A name in `not_found` leaves too."""
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    nodes = {"o/a": node("o/a"), "o/gone": None, "o/null": None, "o/b": node("o/b"),
             "o/shut": None, "o/fork": None}  # fmt: skip
    call = []
    errors = {"o/gone": ("NOT_FOUND",), "o/shut": ("FORBIDDEN",), "o/fork": ("NOT_FOUND", "parent")}
    fake_gh(monkeypatch, nodes, call, errors)
    unclear = ["o/null", "o/shut", "o/fork"]

    def result():
        return {
            "candidates": [_candidate(name, "hn") for name in ["o/a", "o/gone", *unclear, "o/b"]]
            + [_candidate("o/old", "catalog")],
            "web": {"candidates": [{"name": "o/gone"}, {"name": "o/b"}]},
            "name_guesses": {"given": [], "found": ["o/gone", "o/a"]},
            "hub_neighbors": ["o/gone"],
            "channel_pool": ["o/b", "o/gone"],
            "not_found": ["o/old"],
        }

    for run in range(2):
        refreshed = result()
        with disk_cache.run_scope():
            enrich.refresh(refreshed)
        assert [c["name"] for c in refreshed["candidates"]] == ["o/a", *unclear, "o/b"]
        assert refreshed["web"]["candidates"] == [{"name": "o/b"}]
        assert refreshed["name_guesses"]["found"] == ["o/a"]
        assert not refreshed["hub_neighbors"] and refreshed["channel_pool"] == ["o/b"]
        assert refreshed["not_found"] == ["o/gone", "o/old"]
        assert len(call) == 2 + run  # 7 names: two requests; then one for the unclear ones
        assert '"gone"' not in call[-1] or run == 0


def test_with_the_batch_read_off_the_list_stays_as_it_is(monkeypatch):
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    candidates = [_candidate("o/a", "hn"), _candidate("o/b", "hn", stars=3)]
    result = {"candidates": [dict(a) for a in candidates]}
    with disk_cache.run_scope():
        enrich.refresh(result)
    assert result["candidates"] == candidates
    # (the exam) a repo of `not_found` that a channel brought back leaves all the same
    result["candidates"].insert(1, _candidate("o/gone", "extra channel: dir"))
    result |= {"not_found": ["o/gone"], "channel_pool": ["o/gone"]}
    enrich.refresh(result)
    assert result["candidates"] == candidates and result["channel_pool"] == []


def test_enrichment_removes_a_repo_that_answers_404_whatever_its_source(monkeypatch):
    """An HN, package or list candidate: a repo with HTTP status 404 leaves the candidates and a
    note stays; any other error (502, timeout) does not drop the candidate, even if "404" appears
    in the message or in the name."""
    errors = {
        "repos/o/dead": Unavailable("gh: Not Found", None, net.Http(404)),
        "repos/o/broken": Unavailable("HTTP Error 502: Bad Gateway", None, net.Http(502)),
        "repos/o/http404": Unavailable("timeout (20 s) (gh api repos/o/http404)"),
        "repos/o/c404": Unavailable("HTTP Error 502: 404 upstream", None, net.Http(502)),
    }

    def read_github(path, *_a, **_k):
        if path in errors:
            raise errors[path]
        return json.dumps({"full_name": "o/alive", "stargazers_count": 7})

    monkeypatch.setattr(remote_search, "read_github", read_github)
    candidates = {
        name: candidate_rows.empty_candidate(name, "")
        for name in ("o/dead", "o/broken", "o/http404", "o/c404")
    }
    candidates["o/alive"] = candidate_rows.empty_candidate("o/alive", "")
    unavailable: Failures = {}
    assert enrich.enrich_all(candidates, unavailable) == ["o/dead"]
    assert sorted(candidates) == ["o/alive", "o/broken", "o/c404", "o/http404"]
    assert candidates["o/alive"]["stars"] == 7 and Side("repos", "o/dead") in unavailable


def test_enrichment_keeps_a_known_description_when_github_has_none(monkeypatch):
    """A registry's or a list's description stays when the repo has none on GitHub; GitHub's own
    description still replaces it."""
    described = {"o/bare": None, "o/own": "GitHub's words"}
    monkeypatch.setattr(
        remote_search,
        "read_github",
        lambda path, *_a, **_k: json.dumps(
            {"full_name": path[6:], "stargazers_count": 3, "description": described[path[6:]]}
            | {"topics": ["retry-queue"]}
        ),
    )
    candidates = {name: candidate_rows.empty_candidate(name, "") for name in described}
    for candidate in candidates.values():
        candidate["description"] = "the registry's words"
        candidate["text"] = "a list says"
    enrich.enrich_all(candidates, {})
    assert candidates["o/bare"]["description"] == "the registry's words"
    assert candidates["o/own"]["description"] == "GitHub's words"
    text = candidates["o/own"]["text"]  # what the ranking reads: GitHub's words join the known ones
    assert "retry-queue" in text and "GitHub's words" in text and "a list says" in text


@pytest.mark.parametrize(("known", "on_github", "kept"), [
    (None, None, "?"), ("", None, "?"), ("   ", None, "?"),
    ("the registry's words", "   ", "the registry's words"),
])  # fmt: skip
def test_a_blank_description_counts_as_none(monkeypatch, known, on_github, kept):
    """An empty or blank description on either side is unknown: it neither stays nor replaces."""
    monkeypatch.setattr(
        remote_search,
        "read_github",
        lambda *_a, **_k: json.dumps(
            {"full_name": "o/r", "stargazers_count": 3, "description": on_github}
        ),
    )
    candidates = {"o/r": candidate_rows.empty_candidate("o/r", "") | {"description": known}}
    enrich.enrich_all(candidates, {})
    assert candidates["o/r"]["description"] == kept


def test_an_unexpected_error_of_enrichment_is_noted_per_candidate(monkeypatch):
    def read_github(path, *_a, **_k):
        if path == "repos/o/a":
            raise IndexError("x")
        return json.dumps({"full_name": path[6:], "stargazers_count": 50})

    monkeypatch.setattr(remote_search, "read_github", read_github)
    candidates = {
        name: candidate_rows.empty_candidate(name, f"https://github.com/{name}")
        for name in ("o/a", "o/b")
    }
    unavailable: Failures = {}
    enrich.enrich_all(candidates, unavailable)
    assert (
        unavailable == {Side("repos", "o/a"): "internal error: IndexError"}
        and candidates["o/b"]["stars"] == 50
    )


def test_no_readme_is_read_for_a_candidate_that_already_matches(monkeypatch):
    asked = []
    monkeypatch.setattr(
        remote_search, "read_github", lambda path, **_: asked.append(path) or "# intro"
    )
    rows = {
        name: candidate_rows.empty_candidate(name, "") | {"readme": True, "text": text}
        for name, text in (("o/full", "link checker"), ("o/part", "link"))
    }
    enrich.read_readmes(rows, [{"link"}, {"checker"}], {})
    assert asked == ["repos/o/part/readme"]


def test_no_readme_is_read_while_the_allowance_is_low(monkeypatch):
    monkeypatch.setattr(github_allowance, "STATE", {"remaining": 10.0, "reset": None})
    monkeypatch.setattr(
        remote_search, "read_github", lambda *a, **k: pytest.fail("a README was read")
    )
    enrich.read_readmes(
        {"o/a": {"name": "o/a", "readme": True, "stars": 5, "text": "o/a"}}, [{"x"}], {}
    )


def test_a_measure_that_github_does_not_name_leaves_the_known_one(tmp_path, monkeypatch):
    """A live "?" says nothing: the push date, the owner and the homepage of the row stay."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    fake_gh(monkeypatch, {"o/r": node("o/r", pushedAt=None, owner=None)}, [])
    known = {"last_push": "2026-10-01", "owner": "organization", "homepage": "https://r.example"}
    row = _candidate("o/r", "catalog", stars=5, **known)
    with disk_cache.run_scope():
        enrich.refresh({"candidates": [row]})
    assert row["stars"] == 722
    assert {key: row[key] for key in known} == known


def test_a_web_candidate_behind_the_first_rows_gets_todays_name(tmp_path, monkeypatch):
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    fake_gh(monkeypatch, {"o/old": node("o/new")}, [])
    rows = [_candidate("tool", "npm"), _candidate("o/old", "web")]
    result = {"candidates": rows, "web": {"candidates": [{"name": "o/old"}]}}
    with disk_cache.run_scope():
        enrich.refresh(result, first=1)
    assert [row["name"] for row in result["candidates"]] == ["tool", "o/new"]
    assert result["web"]["candidates"] == [{"name": "o/new"}]


def test_a_row_without_a_language_gets_the_one_of_github(monkeypatch):
    live = {"name": "o/cron", "language": "Rust", "stars": 5, "sources": []}
    monkeypatch.setattr(enrich, "_live", lambda _: dict(live))
    monkeypatch.setattr(enrich.github_batch, "prefetch", lambda _: set())
    for known, expected in (("?", "Rust"), ("Go", "Go")):
        row = {"name": "o/cron", "language": known, "sources": ["crates"]}
        s = {"candidates": [row], "unavailable": {}, "not_found": []}
        enrich.refresh(s, ["o/cron"])
        assert s["candidates"][0]["language"] == expected
