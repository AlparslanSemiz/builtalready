"""The batched read of repositories and READMEs and its persistent cache (measures 7 days,
READMEs 30, "missing" 1 day; off while the exam cache is on)."""

import contextlib
import json
import os
import time

import pytest

from builtalready.core.failures import Side
from builtalready.infra import disk_cache, net
from builtalready.infra.net import Unavailable
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_batch, live_names
from tests.fake_gh import fake_gh, files_node, node

DAY = 24 * 3600


def _two(t: float) -> tuple[float, float]:
    return t, t


@pytest.fixture
def persistent(tmp_path, monkeypatch):
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path / "repo")
    (tmp_path / "repo").mkdir()
    return tmp_path / "repo"


LINK = "packages/zod/README.md"  # what GraphQL gives for a symbolic link: its target, not the file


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
    assert github_batch.is_current(shaped[1])  # a release-less record is not read again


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
        in_run = json.loads(remote_search.read_github("repos/o/c"))
        assert github_batch.is_current(in_run)
        enrich.enrich_all(newer, {})
    assert all(github_batch.is_current(record) for record in checked.values()) and len(call) == 3
    assert '"a"' not in call[1]  # the batched answer of the first run was kept on disk
    assert [row["last_release"] for row in newer.values()] == ["2026-12-18", *["2026-12-15"] * 2]


def test_a_record_of_an_earlier_query_is_read_again(persistent, monkeypatch):
    """After an upgrade that asks GitHub for one more fact, a stored record lacks that fact."""
    call = []
    fake_gh(monkeypatch, {"o/a": node("o/a")}, call)
    for query_id, calls in (("before", 1), ("before", 1), ("after", 2)):
        monkeypatch.setattr(github_batch, "QUERY_ID", query_id)
        with disk_cache.run_scope():
            github_batch.prefetch(["o/a"])
        assert len(call) == calls


def test_every_fact_of_the_query_reaches_the_candidate(persistent, monkeypatch):
    """The whole way of the real command: query, answer, stored record, renewed row."""
    facts = {
        "stargazerCount": 41,
        "createdAt": "2020-01-02T00:00:00Z",
        "pushedAt": "2026-11-12T00:00:00Z",
        "homepageUrl": "https://a.example",
        "description": "what it does",
        "latestRelease": {"publishedAt": "2026-10-11T00:00:00Z"},
        "issues": {"totalCount": 3},
        "pullRequests": {"totalCount": 4},
        "isArchived": True,
    }
    fake_gh(monkeypatch, {"o/a": node("o/a", **facts)}, [])
    row = enrich.candidate_rows.candidate_from_repo({"full_name": "o/a"})
    with disk_cache.run_scope():
        enrich.refresh({"candidates": [row]})
    assert (row["stars"], row["created"], row["last_push"]) == (41, "2020-01-02", "2026-11-12")
    assert (row["last_release"], row["open_issues"]) == ("2026-10-11", 7)
    assert (row["homepage"], row["description"]) == ("https://a.example", "what it does")
    assert row["archived"] and row["license"] == "ISC" and row["owner"].startswith("person")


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
    assert absent == ["o/gone"] and Side("repos", "o/gone") in notes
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
    monkeypatch.setattr(net, "is_installed", lambda: True)  # `gh` is there, and not used
    monkeypatch.setattr(github_batch.github_cli, "gh", lambda *a, **k: pytest.fail("gh was called"))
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
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(github_batch.github_cli, "gh", lambda *a, **k: pytest.fail("gh was called"))
    github_batch.prefetch(["o/a"])
    assert github_batch.persistent("repos/o/a", False, lambda: "network") == "network"


def test_the_readme_batch_handles_name_variants_and_falls_back_to_rest_when_not_found(
    persistent, monkeypatch
):
    queries, rest = [], []
    monkeypatch.setattr(net, "is_installed", lambda: True)

    def gh(*arg, **_k):
        queries.append(arg[-1])
        data = {"r0": files_node(f0=None, f1="# small readme"), "r1": files_node(f0=None)}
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
    assert (
        len(queries) == 1
        and '"readme.md"' in queries[0]
        and rest == ["repos/o/b", "repos/o/b/readme"]
    )
    with disk_cache.run_scope():  # the second run reads from disk
        github_batch.prefetch_readmes(["o/a", "o/b"])
    assert len(queries) == 1


@pytest.mark.parametrize("target", [LINK, "Readme", "docs/Getting Started.md"])
def test_a_readme_that_is_a_symbolic_link_is_read_by_rest_also_when_the_link_is_on_disk(
    persistent, monkeypatch, target
):
    path, queries = "repos/o/a/readme", []
    fake_gh(monkeypatch, {"o/a": files_node(f0=(target, 0o120000), f2="other")}, queries)
    monkeypatch.setattr(remote_search, "github", lambda *_a, **_k: "# Zod\n\nnpm install zod")
    file = github_batch.disk_file(path, True)
    assert file is not None
    file.with_suffix(".txt").write_text(target, encoding="utf-8")  # stored by an earlier version
    for _ in range(2):  # the second run reads the real text from disk
        with disk_cache.run_scope():
            github_batch.prefetch_readmes(["o/a"])
            assert remote_search.read_github(path, raw=True).startswith("# Zod")
    assert len(queries) == 1


def test_a_readme_has_line_feeds_only_from_the_network_and_from_disk(persistent):
    path = "repos/o/a/readme"
    assert github_batch.persistent(path, True, lambda: "one\r\ntwo") == "one\ntwo"
    file = github_batch.disk_file(path, True)
    assert file
    disk_cache.write(file.with_suffix(".txt"), "stored by\r\nan earlier version")
    unread = pytest.fail
    assert github_batch.persistent(path, True, unread) == "stored by\nan earlier version"


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("onnx_checkpoints", None),
        ("v1.0.0", "D"),
        ("2.0-models", "D"),
        ("nightly", "D"),
        (None, "D"),
    ],
)
def test_an_upload_of_model_weights_is_no_release(tag, expected):
    assert github_batch._released({"tagName": tag, "publishedAt": "D"}) == expected
