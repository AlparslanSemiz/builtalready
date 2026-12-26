"""Speed and the GitHub allowance: repo measures come in one batch over GraphQL (converted to the
REST shape; what does not come falls back to REST), measures and READMEs live in a persistent
cache (measures 7 days, READMEs 30, "missing" 1 day; off while the exam cache is on), a low
allowance turns on the throttled mode, an exhausted one gives a single incomplete line and exit 3,
one progress line per stage change, "INTERRUPTED" on stdout at SIGTERM, a warning for a Turkish
query without the model."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from builtalready.cli import find
from builtalready.infra import disk_cache, net, progress
from builtalready.infra.net import Unavailable
from builtalready.search import one_query, pipeline
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_allowance, github_batch, github_files, live_names

# conftest turns this off; the test of its own calls the real function
ENABLE_SPEEDUPS = find._enable_speedups
DAY = 24 * 3600


def _two(t: float) -> tuple[float, float]:
    return t, t


def node(name: str, **extra: object) -> dict:
    return {
        "nameWithOwner": name,
        "url": f"https://github.com/{name}",
        "description": "md link checker",
        "stargazerCount": 722,
        "pushedAt": "2026-10-22T09:25:26Z",
        "isArchived": False,
        "owner": {"__typename": "User"},
        "licenseInfo": {"spdxId": "ISC"},
        "primaryLanguage": {"name": "JavaScript"},
        "repositoryTopics": {"nodes": [{"topic": {"name": "markdown"}}, {"topic": {"name": "a"}}]},
        "issues": {"totalCount": 16},
        "pullRequests": {"totalCount": 3},
    } | extra


@pytest.fixture
def persistent(tmp_path, monkeypatch):
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path / "repo")
    (tmp_path / "repo").mkdir()
    return tmp_path / "repo"


def fake_gh(
    monkeypatch, nodes: dict[str, dict | None], call: list, errors: dict[str, tuple] | None = None
) -> None:
    """GraphQL: `nodes` answer the aliases of the query; None is a null node (gh exits non-zero).
    `errors`: name → (type, *path inside the alias) of an error entry, e.g. ("NOT_FOUND",)."""
    monkeypatch.setattr(net, "is_installed", lambda: True)
    errors = errors or {}

    def gh(*arg, **_k):
        query = arg[-1]
        call.append(query)
        names = [a for a in nodes if f'"{a.split("/")[1]}"' in query]
        data = {f"r{i}": nodes[a] for i, a in enumerate(names)}
        entries = [
            {"type": errors[a][0], "path": [f"r{i}", *errors[a][1:]]}
            for i, a in enumerate(names)
            if a in errors
        ]
        output = json.dumps({"data": data} | ({"errors": entries} if entries else {}))
        if None in data.values():
            raise subprocess.CalledProcessError(1, ["gh"], output=output, stderr="NOT_FOUND")
        return output

    monkeypatch.setattr(github_batch.github_cli, "gh", gh)


def test_a_graphql_node_converted_to_the_rest_shape_gives_the_same_candidate():
    rest = github_batch.rest_shape(node("tcort/markdown-link-check"))
    candidate = enrich.candidate_rows.candidate_from_repo(rest)
    assert (
        candidate["stars"] == 722
        and candidate["license"] == "ISC"
        and candidate["open_issues"] == 19
    )
    assert candidate["owner"] == "person" and candidate["language"] == "JavaScript"
    assert candidate["topics"] == ["a", "markdown"]
    assert github_batch.rest_shape(node("o/a", licenseInfo=None))["license"] is None
    archive = enrich.candidate_rows.candidate_from_repo(
        github_batch.rest_shape(node("o/a", isArchived=True))
    )
    assert archive["archived"] and "archived" in archive["owner"]
    released = {"latestRelease": {"publishedAt": "2026-12-15T10:00:00Z"}}
    shaped = [github_batch.rest_shape(node("o/a", **extra)) for extra in (released, {})]
    shaped += [{"full_name": "o/a", "latest_release_at": "2026-00-00"}, {"full_name": "o/a"}]
    dates = [enrich.candidate_rows.candidate_from_repo(shape)["last_release"] for shape in shaped]
    assert dates == ["2026-12-15", "?", "?", "?"]  # a release, none (null), not a date, REST
    assert github_batch.RELEASE in shaped[1]  # a release-less record is not read again


def test_a_rest_record_is_read_again_by_the_batch_and_replaced_on_disk_and_in_the_run(
    persistent, monkeypatch
):
    """A web candidate read by REST (no release date) before the live read; the next run needs
    no request for it, the live check of names reads a REST record again; `enrich_all` raises an
    older or unknown date to GitHub's and keeps a later package date."""
    rest = {"stargazers_count": 5, "fork": False}
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: json.dumps(rest | {"full_name": path[6:]})
    )
    call = []
    released = {"latestRelease": {"publishedAt": "2026-12-15T10:00:00Z"}}
    nodes: dict[str, dict | None] = {
        name: node(name, **released) for name in ("o/a", "o/b", "o/c", "o/d", "o/e")
    }
    fake_gh(monkeypatch, nodes, call)
    row = {"name": "o/a", "stars": 5, "last_release": "2026-06-17", "sources": []}
    result = {"candidates": [row]}
    with disk_cache.run_scope():
        remote_search.read_github("repos/o/a")  # the web check
        enrich.refresh(result)
    assert row["last_release"] == "2026-12-15" and len(call) == 1
    dates = {"o/b": "2026-12-18", "o/d": "2026-06-17", "o/e": "?"}
    newer = {name: {"name": name, "stars": "?", "last_release": day} for name, day in dates.items()}
    with disk_cache.run_scope():
        remote_search.read_github("repos/o/c")
        checked = live_names.batched(["o/a", "o/c"])
        assert github_batch.RELEASE in json.loads(remote_search.read_github("repos/o/c"))  # run
        enrich.enrich_all(newer, {})
    assert (
        all(github_batch.RELEASE in (record or {}) for record in checked.values())
        and len(call) == 3
    )
    assert '"a"' not in call[1]  # the batched answer of the first run was kept on disk
    assert [row["last_release"] for row in newer.values()] == ["2026-12-18", *["2026-12-15"] * 2]


def test_a_gone_repo_with_a_fresh_rest_record_is_not_asked_again(persistent, monkeypatch):
    """GitHub's NOT_FOUND removes a REST record (no release field) that would hide "missing"."""
    monkeypatch.setattr(remote_search, "github", lambda path, *a, **k: '{"full_name": "o/gone"}')
    call = []
    fake_gh(monkeypatch, {"o/gone": None}, call, {"o/gone": ("NOT_FOUND",)})
    for _ in range(2):
        with disk_cache.run_scope():
            with contextlib.suppress(Unavailable):  # the record, then the kept 404
                remote_search.read_github("repos/o/gone")
            assert github_batch.prefetch(["o/gone"]) == {"o/gone"}
    assert len(call) == 1


def test_the_batch_read_is_one_request_and_what_does_not_come_falls_back_to_rest(
    persistent, monkeypatch
):
    call, rest = [], []
    fake_gh(
        monkeypatch, {"o/found": node("o/found"), "o/gone": None, "o/moved": node("new/name")}, call
    )

    def github(path, param=None, raw=False):
        rest.append(path)
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    monkeypatch.setattr(remote_search, "github", github)
    names = ("o/found", "o/gone", "o/moved")
    candidates = {a: {"name": a, "stars": "?"} for a in names}
    with disk_cache.run_scope():
        absent = enrich.enrich_all(candidates, notes := {})
    # only what GraphQL did not give goes to REST
    assert len(call) == 1 and rest == ["repos/o/gone"]
    # the meaning of 404 is the same: the candidate leaves
    assert absent == ["o/gone"] and "repos/o/gone" in notes
    # `o/moved` moved to a new name
    assert candidates["o/found"]["stars"] == 722 and candidates["o/moved"]["name"] == "new/name"
    call.clear()
    with disk_cache.run_scope():  # second run: the measure and "missing" come from disk, no network
        assert enrich.enrich_all({a: {"name": a, "stars": "?"} for a in names}, {}) == ["o/gone"]
    assert not call and rest == ["repos/o/gone"]


def test_without_graphql_or_gh_each_repo_goes_to_rest_one_by_one(persistent, monkeypatch):
    read = []
    monkeypatch.setattr(net, "is_installed", lambda: False)
    monkeypatch.setattr(
        remote_search,
        "github",
        lambda path, *a, **k: (
            read.append(path) or json.dumps({"full_name": path[6:], "stargazers_count": 5})
        ),
    )
    with disk_cache.run_scope():
        enrich.enrich_all({"o/a": {"name": "o/a", "stars": "?"}}, {})
    assert read == ["repos/o/a"]
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(github_batch.github_cli, "gh", lambda *a, **k: "broken")
    with disk_cache.run_scope():
        enrich.enrich_all({"o/b": {"name": "o/b", "stars": "?"}}, {})
    assert read == ["repos/o/a", "repos/o/b"]


@pytest.mark.parametrize(
    ("path", "raw", "ttl"),
    [("repos/o/a", False, 7 * DAY), ("repos/o/a/readme", True, 30 * DAY)],
)
def test_persistent_ttl_and_a_missing_repo_for_one_day(persistent, path, raw, ttl):
    counter = []

    def fetch():
        counter.append(1)
        return "{}"

    assert (
        github_batch.persistent(path, raw, fetch)
        == github_batch.persistent(path, raw, fetch)
        == "{}"
    )
    file = next(persistent.glob("*.txt"))
    os.utime(file, _two(time.time() - ttl + 60))
    github_batch.persistent(path, raw, fetch)
    assert len(counter) == 1
    os.utime(file, _two(time.time() - ttl - 60))
    github_batch.persistent(path, raw, fetch)
    assert len(counter) == 2

    def absent():
        counter.append(1)
        raise Unavailable("404", None, net.Http(404))

    for _ in range(2):
        with pytest.raises(Unavailable) as error:
            github_batch.persistent("repos/o/gone", False, absent)
        assert error.value.http.state == 404
    assert len(counter) == 3  # "missing" comes from disk
    os.utime(next(persistent.glob("*.missing")), _two(time.time() - DAY - 60))
    with pytest.raises(Unavailable):
        github_batch.persistent("repos/o/gone", False, absent)
    assert len(counter) == 4


def test_persistent_errors_and_searches_are_not_stored_and_it_is_closed_while_the_exam_cache_is_on(
    persistent, tmp_path, monkeypatch
):
    with pytest.raises(Unavailable):
        github_batch.persistent(
            "repos/o/a", False, lambda: (_ for _ in ()).throw(Unavailable("503"))
        )
    assert not list(persistent.iterdir())
    github_batch.persistent("search/repositories", False, lambda: "{}")
    assert not list(persistent.iterdir())
    monkeypatch.setitem(disk_cache.STATE, "dir", tmp_path / "exam")
    github_batch.persistent("repos/o/a", False, lambda: "{}")
    github_batch.prefetch(["o/a"])
    assert not list(persistent.iterdir())


def test_with_it_closed_the_persistent_cache_and_the_batch_are_absent(monkeypatch):
    monkeypatch.setattr(github_batch.github_cli, "gh", lambda *a, **k: pytest.fail("gh was called"))
    github_batch.prefetch(["o/a"])
    assert github_batch.persistent("repos/o/a", False, lambda: "network") == "network"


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


def test_throttled_mode_reads_no_readme_and_does_not_enrich_sub_queries(monkeypatch):
    monkeypatch.setattr(github_allowance, "STATE", {"remaining": 10.0, "reset": None})
    monkeypatch.setattr(
        remote_search, "read_github", lambda *a, **k: pytest.fail("a README was read")
    )
    enrich.read_readmes(
        {"o/a": {"name": "o/a", "readme": True, "stars": 5, "text": "o/a"}}, [{"x"}], {}
    )


QUOTA = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"


def test_an_exhausted_allowance_gives_one_incomplete_line_and_exit_3(monkeypatch, capsys):
    def github(path, param=None, raw=False):
        if path.startswith("search/"):
            items = [{"full_name": "o/good", "stargazers_count": 5, "description": "link checker"}]
            return json.dumps({"items": items})
        if path == "rate_limit":
            return json.dumps({"resources": {"core": {"remaining": 0, "reset": 1797433035}}})
        raise Unavailable(QUOTA, None, net.Http(403, {}, QUOTA))

    monkeypatch.setattr(github_allowance, "STATE", {"remaining": None, "reset": None})
    for module in (one_query, remote_search, github_allowance):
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


def test_a_secondary_limit_or_another_error_does_not_count_as_an_exhausted_allowance():
    assert github_allowance.is_exhausted(QUOTA) and not github_allowance.is_exhausted(
        "You have exceeded a secondary rate limit"
    )
    result = {"unavailable": {"repos/o/a": "HTTP 503"}}
    github_allowance.collapse_exhausted_notes(result)
    assert result == {"unavailable": {"repos/o/a": "HTTP 503"}}


def test_progress_prints_one_line_per_stage_change_and_a_pulse_every_time(monkeypatch, capsys):
    monkeypatch.setitem(progress.PROGRESS, "head", time.monotonic())
    monkeypatch.setitem(progress.PROGRESS, "last", None)
    for stage in ("searching: a", "searching: b", "enriching: 3", "searching: c"):
        progress.progress(stage)
    progress.progress("waiting: model", True)
    progress.progress("waiting: model", True)
    rows = capsys.readouterr().err.splitlines()
    stages = [row.split("] ")[1] for row in rows]
    assert stages == ["searching: a", "enriching: 3", "searching: c", *["waiting: model"] * 2]


def test_the_command_prints_its_first_line_at_once_and_stdout_stays_clean(monkeypatch, capsys):
    # main sets it up; monkeypatch restores it at the end
    monkeypatch.setitem(progress.PROGRESS, "head", None)
    monkeypatch.setitem(progress.PROGRESS, "last", None)
    monkeypatch.setattr(pipeline, "scan", lambda *a, **k: pytest.fail("done"))
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True, raising=False)
    with pytest.raises(pytest.fail.Exception):
        find.main(["markdown link checker", "--json"])
    output = capsys.readouterr()
    assert "[  0 s] started: markdown link checker" in output.err and not output.out


def test_sigterm_prints_interrupted_to_stdout_and_exits_143(monkeypatch, capsys):
    monkeypatch.setitem(progress.PROGRESS, "head", None)
    exit_info, killed = [], []

    def interrupted(*_a, **_k):
        signal.raise_signal(signal.SIGTERM)  # os.kill would end the process on Windows
        time.sleep(0.5)  # the handler runs here
        return pytest.fail("SIGTERM was not handled")

    monkeypatch.setattr(pipeline, "scan", interrupted)
    monkeypatch.setattr(find, "kill_children", lambda: killed.append(1))

    def out_path(code):
        exit_info.append(code)
        raise SystemExit(code)

    monkeypatch.setattr(find.os, "_exit", out_path)
    previous = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        find.main(["markdown link checker"])
    assert exit_info == [143] and killed == [1]
    assert capsys.readouterr().out.startswith("builtalready: INTERRUPTED, no result")
    assert signal.getsignal(signal.SIGTERM) == previous  # the handler is back


def test_a_turkish_query_without_the_model_gives_a_warning_and_is_incomplete(empty_network):
    result = pipeline.scan("sunucu izleme arac\u0131", model=False)  # Turkish on purpose
    assert result["incomplete"] and result["incomplete_reasons"][0] == pipeline.NON_ENGLISH_WARNING
    assert find.table(result).startswith(f"INCOMPLETE RESULT: {pipeline.NON_ENGLISH_WARNING}")
    assert not pipeline.scan("server monitoring tool", model=False)["incomplete"]


def test_the_scan_moves_a_dead_candidate_back(empty_network, monkeypatch):
    def repo(name, push, stars=30):
        return {"full_name": name, "stargazers_count": stars, "pushed_at": push, "description": "x"}

    dead = repo("o/disk-usage", "2019-01-01", 140)  # leads by score: fully relevant, many stars
    items = [dead, *(repo(f"o/disk-c{i}", "2026-12-01") for i in range(11))]
    for module in (one_query, remote_search):
        monkeypatch.setattr(module, "github", lambda *a, **k: json.dumps({"items": items}))
    names = [a["name"] for a in pipeline.scan("disk usage", model=False)["candidates"]]
    # it was 7th by score; now it is behind the live ones that follow
    assert names[-1] == "o/disk-usage"


def _files(**entries):
    """The node of a repository with these files: a text, (text, mode) or None."""
    pairs = {k: v if isinstance(v, tuple) else (v, 0o100644) for k, v in entries.items() if v}
    files = {k: {"mode": mode, "object": {"text": text}} for k, (text, mode) in pairs.items()}
    return {"head": dict.fromkeys(entries) | files}


def test_the_readme_batch_handles_name_variants_and_falls_back_to_rest_when_not_found(
    persistent, monkeypatch
):
    queries, rest = [], []
    monkeypatch.setattr(net, "is_installed", lambda: True)

    def gh(*arg, **_k):
        queries.append(arg[-1])
        data = {"r0": _files(f0=None, f1="# small readme"), "r1": _files(f0=None)}
        return json.dumps({"data": data})

    monkeypatch.setattr(github_batch.github_cli, "gh", gh)
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: rest.append(path) or "# rest"
    )
    with disk_cache.run_scope():
        github_batch.prefetch_readmes(["o/a", "o/b"])
        assert remote_search.read_github("repos/o/a/readme", raw=True) == "# small readme"
        # docs/README and the like: REST
        assert remote_search.read_github("repos/o/b/readme", raw=True) == "# rest"
    assert len(queries) == 1 and '"readme.md"' in queries[0] and rest == ["repos/o/b/readme"]
    with disk_cache.run_scope():  # the second run reads from disk
        github_batch.prefetch_readmes(["o/a", "o/b"])
    assert len(queries) == 1


def test_pool_names_are_the_first_candidates_then_web_hub_and_channel_names():
    result = {
        "candidates": [{"name": f"o/a{i}"} for i in range(40)],
        "web": {"candidates": [{"name": "w/x"}]},
        "hub_neighbors": ["d/y"],
        "channel_pool": ["k/z"],
    }
    names = pipeline.pool_names(result)
    assert names[: pipeline.judging.POOL] == [f"o/a{i}" for i in range(pipeline.judging.POOL)]
    assert names[pipeline.judging.POOL :] == ["w/x", "d/y", "k/z"]


SEARCH_ALLOWANCE = Unavailable("API rate limit exceeded", None, net.Http(403, {}, "rate limit"))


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

    for module in (one_query, remote_search):
        monkeypatch.setattr(module, "github", github)
    result = pipeline.scan("disk usage", model=False)
    assert result["incomplete"] is missing
    skipped = [a for a in result["searches"]["skipped"] if a.endswith(" · allowance")]
    assert bool(skipped) is missing and set(counter.values()) == {min(drop, 1) + 1}


def test_small_files_of_several_repositories_come_in_one_request(persistent, monkeypatch):
    call = []
    nodes = {"o/a": _files(f0="{}", f1=None), "o/b": None}
    fake_gh(monkeypatch, nodes, call, {"o/b": ("NOT_FOUND",)})
    names = ["o/a", "a-package-without-a-repository", "o/b"]
    files = github_files.read_files(names, ("package.json", "go.mod"))
    assert files == {"o/a": {"package.json": "{}"}, "o/b": {}} and len(call) == 1


LINK = "packages/zod/README.md"  # what GraphQL gives for a symbolic link: its target, not the file


@pytest.mark.parametrize("target", [LINK, "Readme", "docs/Getting Started.md"])
def test_a_readme_that_is_a_symbolic_link_is_read_by_rest_also_when_the_link_is_on_disk(
    persistent, monkeypatch, target
):
    path, queries = "repos/o/a/readme", []
    fake_gh(monkeypatch, {"o/a": _files(f0=(target, 0o120000), f2="other")}, queries)
    monkeypatch.setattr(remote_search, "github", lambda *_a, **_k: "# Zod\n\nnpm install zod")
    file = github_batch.disk_file(path, True)
    assert file is not None
    file.with_suffix(".txt").write_text(target, encoding="utf-8")  # stored by an earlier version
    for _ in range(2):  # the second run reads the real text from disk
        with disk_cache.run_scope():
            github_batch.prefetch_readmes(["o/a"])
            assert remote_search.read_github(path, raw=True).startswith("# Zod")
    assert len(queries) == 1


def test_a_small_file_that_is_a_symbolic_link_is_absent():
    node = _files(f0=(LINK, 0o120000), f1="# Guide")
    assert github_files.texts(node, ("docs/README.md", "docs/index.md")) == {
        "docs/index.md": "# Guide"
    }


def test_small_files_that_github_did_not_give_are_unread_not_empty(persistent, monkeypatch):
    call = []
    empty = _files(f0=None)
    nodes = {"o/a": empty, "o/part": empty, "o/gone": None, "o/closed": None}
    errors = {
        "o/a": ("NOT_FOUND", "head", "f0"),  # the file does not exist
        "o/part": ("SERVICE_UNAVAILABLE", "head", "f0"),  # this null is no answer
        "o/gone": ("NOT_FOUND",),
        "o/closed": ("FORBIDDEN",),
    }
    fake_gh(monkeypatch, nodes, call, errors)
    names = [*nodes, "a-package-without-a-repository"]
    files = github_files.read_files(names, ("package.json",))
    assert files == {"o/a": {}, "o/gone": {}} and len(call) == 1
    assert github_files.unread(names, files) == ["o/part", "o/closed"]
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", None)
    assert github_files.unread(names, {}) == []  # the batch reads are off: nothing was asked
