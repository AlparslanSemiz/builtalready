"""The model's `owner/name` guesses that the frozen catalog lacks are read live in the batched
GraphQL request (a fake `gh` here): a confirmed repository that passes the gate stands where the
model named it and is not swapped for a namesake; a refused one goes the old way, a missing one is
not "unverified", and neither is an exact hit in the fresh catalog; only NOT_FOUND means missing;
what arrives replaces the disk record; with nothing unmatched no request goes out; with the batched
read off the old way stays."""

import json
import os
import pathlib
import re
import subprocess
import time

import pytest

from builtalready.infra import disk_cache, net
from builtalready.llm import expansion, judge, named, need_spec
from builtalready.search import pipeline
from builtalready.sources.github import github_batch

RECENT, OLD = "2026-12-01T00:00:00Z", "2020-01-01T00:00:00Z"
NEED = "I need a web server that gets TLS certificates on its own"
FORBIDDEN = "FORBIDDEN"  # a node value: null with a FORBIDDEN error


@pytest.fixture(autouse=True)
def _nothing_on_pypi(monkeypatch):
    monkeypatch.setattr(named.deps_dev, "latest", lambda *_: {})


def node(name, parent=None, stars=300, pushed=RECENT):
    """A GraphQL repository node; with `parent` a fork."""
    return {"nameWithOwner": name, "url": f"https://github.com/{name}", "description": "web server",
            "stargazerCount": stars, "pushedAt": pushed, "isArchived": False,
            "isFork": parent is not None, "parent": parent,
            "issues": {"totalCount": 0}, "pullRequests": {"totalCount": 0}}  # fmt: skip


DEAD_PARENT = {"nameWithOwner": "caddyserver/caddy", "pushedAt": OLD, "isArchived": False}
LIVE_PARENT = DEAD_PARENT | {"pushedAt": "2026-12-10T00:00:00Z"}


@pytest.fixture
def graphql(with_model, tmp_path, monkeypatch):
    """The batched read is on (disk directory, `gh` present); GitHub answers from `nodes`: a name
    that is absent is NOT_FOUND, `FORBIDDEN` is a null node for another reason. Returns (nodes,
    the queries sent)."""
    (tmp_path / "repos").mkdir()
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path / "repos")
    monkeypatch.setattr(net, "is_installed", lambda: True)
    nodes, queries = {}, []

    def gh(*arg, **_):
        queries.append(arg[-1])
        asked = re.findall(r'repository\(owner: "([^"]+)", name: "([^"]+)"\)', arg[-1])
        found = [nodes.get(f"{owner}/{name}") for owner, name in asked]
        data = {
            f"r{i}": value if isinstance(value, dict) else None for i, value in enumerate(found)
        }
        problems = [{"type": value or "NOT_FOUND", "path": [f"r{i}"]}
                    for i, value in enumerate(found) if not isinstance(value, dict)]  # fmt: skip
        output = json.dumps({"data": data, "errors": problems})
        if problems:  # as `gh` does on a partial error
            raise subprocess.CalledProcessError(1, ["gh"], output=output, stderr="error")
        return output

    monkeypatch.setattr(github_batch.github_cli, "gh", gh)
    return nodes, queries


def names(found):
    return [candidate["name"] for candidate in found]


def check(guesses):
    with disk_cache.run_scope():
        return named.check(guesses)


def test_a_maintained_fork_is_not_swapped_for_its_namesake(graphql):
    nodes, queries = graphql
    nodes["fork/caddy"] = node("fork/caddy", DEAD_PARENT)
    assert names(need_spec.resolve_names(["fork/caddy"], [], True)) == ["caddyserver/caddy"]
    checked = check(["fork/caddy", "wrong/caddy"])
    found = named.resolve(["fork/caddy"], [], True, checked)
    assert names(found) == ["fork/caddy"] and found[0]["stars"] == 300 and len(queries) == 1
    # a guess that GitHub does not have still gets the bare name with the spec on
    assert names(named.resolve(["wrong/caddy"], [], True, checked)) == ["caddyserver/caddy"]


def test_a_refused_guess_goes_the_old_way(graphql):
    """A wrong owner that someone owns with 2 stars: with the spec on, the bare name finds the
    catalog's tool as on main; without the spec the name stays among the unverified ones."""
    nodes, _ = graphql
    nodes["randomuser/caddy"] = node("randomuser/caddy", stars=2)
    checked = check(["randomuser/caddy"])
    assert list(checked.refused) == ["randomuser/caddy"]
    assert names(named.resolve(["randomuser/caddy"], [], True, checked)) == ["caddyserver/caddy"]
    assert named.resolve(["randomuser/caddy"], [], False, checked) == []


def test_a_name_github_does_not_have_or_refuses_is_no_exact_hit_in_the_fresh_catalog(
    graphql, fresh
):
    nodes, _ = graphql
    nodes["t/two"] = node("t/two", stars=3)
    nodes["t/three"] = FORBIDDEN
    checked = check(["t/one", "t/two", "t/three"])  # t/three: not read
    assert checked.missing == ["t/one"] and list(checked.refused) == ["t/two"]
    assert names(named.resolve(["t/one", "t/two"], [], False, checked)) == []
    assert names(named.resolve(["t/three"], [], False, named.live_names.NONE)) == ["t/three"]


def test_a_quick_search_keeps_a_confirmed_guess_and_lists_only_what_github_has(graphql):
    nodes, queries = graphql
    nodes["fork/caddy"] = node("fork/caddy", DEAD_PARENT)
    nodes["other/tool"] = node("other/tool", stars=3)  # refused: under 10 stars
    suggestion = {"queries": [], "names": ["fork/caddy", "o/made-up", "caddy", "other/tool"]}
    s = {"query": NEED, "candidates": [], "sources_checked": ["hn"], "unavailable": {},
         "not_applicable": {}}  # fmt: skip
    expansion.expand(NEED, lambda q: s, lambda prompt: suggestion)
    pipeline._list_made_up_names(s)  # pyright: ignore[reportPrivateUsage]
    assert names(s["candidates"]) == ["fork/caddy", "caddyserver/caddy"]
    assert s["candidates"][0]["sources"] == ["model-name"]
    assert s["unresolved_names"] == ["other/tool"] and len(queries) == 1  # not the 404


def test_only_not_found_is_missing_and_nothing_else_is_kept(graphql):
    nodes, queries = graphql
    nodes["o/locked"] = FORBIDDEN
    first = check(["o/locked", "o/gone"])
    assert first.missing == ["o/gone"] and first.settled() == {"o/gone"}
    second = check(["o/locked", "o/gone"])  # the 404 comes from disk; FORBIDDEN is asked again
    assert second.missing == ["o/gone"] and len(queries) == 2 and '"locked"' in queries[1]
    assert '"gone"' not in queries[1]


def test_a_disk_record_without_the_fork_fields_is_replaced(graphql):
    """Measures written before the fork fields were fetched are read again once and replaced,
    also by GitHub's "missing" when the repository has gone since."""
    nodes, queries = graphql
    nodes["fork/caddy"] = node("fork/caddy", LIVE_PARENT)
    for name in ("fork/caddy", "gone/caddy"):
        old = json.dumps({"full_name": name, "stargazers_count": 300, "pushed_at": RECENT})
        github_batch.persistent(f"repos/{name}", False, lambda old=old: old)
    for _ in range(2):  # the second check reads both from disk
        checked = check(["fork/caddy", "gone/caddy"])
        assert list(checked.refused) == ["fork/caddy"] and checked.missing == ["gone/caddy"]
    assert len(queries) == 1


def test_names_in_other_case_are_asked_once(graphql):
    _, queries = graphql
    assert check(["O/Missing", "o/missing"]).missing == ["o/missing"]
    assert len(re.findall(r"repository\(", queries[0])) == 1


def test_no_request_when_every_guess_is_local_and_at_most_two_for_eight(graphql):
    _, queries = graphql
    with disk_cache.run_scope():
        assert named.check(["caddyserver/caddy", "caddy", "made-up-tool"]) == named.live_names.NONE
        assert not queries
        named.check([f"o/t{i}" for i in range(8)])
    assert len(queries) == 2


def test_with_the_batched_read_off_the_old_way_stays(with_model, monkeypatch):
    """As in the exam command: `gh` is there, but the batched read is not turned on."""
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(github_batch.github_cli, "gh", lambda *_, **__: pytest.fail("gh call"))
    checked = check(["fork/caddy"])
    assert checked == named.live_names.NONE
    found = named.resolve(["fork/caddy", "caddy"], [], True, checked)
    assert names(found) == names(need_spec.resolve_names(["fork/caddy", "caddy"], [], True))
    assert names(found) == ["caddyserver/caddy"]


def test_a_rest_record_without_the_fork_fields_is_not_taken_as_no_fork(with_model, monkeypatch):
    """The judge's REST read can meet a cached GraphQL record of before: it is not read."""
    old = json.dumps({"full_name": "fork/caddy", "stargazers_count": 300, "pushed_at": RECENT})
    monkeypatch.setattr(named.live_names.remote_search, "read_github", lambda *_, **__: old)
    with disk_cache.run_scope():
        checked = named.live_names.check(["fork/caddy"], rest=True)
    assert checked.settled() == set()


def test_a_guess_github_moved_is_a_candidate_and_not_also_unverified(graphql):
    nodes, _ = graphql
    nodes["acme/legacy-tool"] = node("acme/modern-tool")  # GitHub follows the rename
    suggestion = {"queries": [], "names": ["acme/legacy-tool"]}
    s = {"query": NEED, "candidates": [], "sources_checked": ["hn"], "unavailable": {},
         "not_applicable": {}}  # fmt: skip
    expansion.expand(NEED, lambda q: s, lambda prompt: suggestion)
    pipeline._list_made_up_names(s)  # pyright: ignore[reportPrivateUsage]
    assert names(s["candidates"]) == ["acme/modern-tool"] and "unresolved_names" not in s


def test_after_the_first_check_the_judge_reads_by_rest_only(graphql, monkeypatch):
    _, queries = graphql
    record = json.dumps({"full_name": "o/x", "stargazers_count": 300, "fork": False})
    rest = []
    monkeypatch.setattr(
        named.live_names.remote_search,
        "read_github",
        lambda path, *_, **__: rest.append(path) or record,
    )
    tried = {"given": ["o/x"], "found": [], "checked": []}  # the first check could not read it
    with disk_cache.run_scope():
        assert judge.name_guesses({"candidates": [], "name_guesses": tried})[0] == ["o/x"]
    assert not queries and rest == ["repos/o/x"]


def disk(name, suffix):
    file = github_batch.disk_file(f"repos/{name}", False)
    assert file is not None
    return file.with_suffix(suffix)


def test_a_failed_write_keeps_the_other_record_and_missing_comes_after_the_record_went(
    graphql, monkeypatch
):
    nodes, _ = graphql
    nodes["o/a"] = node("o/a")
    write = disk_cache.write
    write(disk("o/a", ".missing"), "")
    old = time.time() - 2 * github_batch.MISSING_TTL  # expired: o/a is asked again
    os.utime(disk("o/a", ".missing"), (old, old))
    monkeypatch.setattr(named.live_names.disk_cache, "write", lambda *_: "could not write")
    check(["o/a"])
    assert disk("o/a", ".missing").exists()  # the new record was not written: "missing" stays
    write(disk("o/b", ".txt"), json.dumps({"full_name": "o/b"}))
    seen = []
    monkeypatch.setattr(
        named.live_names.disk_cache,
        "write",
        lambda path, text: seen.append(disk("o/b", ".txt").exists()) or write(path, text),
    )
    check(["o/b"])  # o/b is not on GitHub now
    assert seen == [False] and disk("o/b", ".missing").exists()


def test_a_file_that_cannot_be_removed_does_not_lose_the_batch(graphql, monkeypatch):
    nodes, _ = graphql
    nodes["o/a"] = node("o/a")

    def refuse(*_, **__):
        raise PermissionError("read-only")

    monkeypatch.setattr(pathlib.Path, "unlink", refuse)
    assert list(check(["o/a", "o/gone"]).admitted) == ["o/a"]


def test_a_scoped_npm_name_stands_for_the_repository_in_its_record(graphql, monkeypatch):
    """`@t3-oss/env-core` was only listed as "not among the candidates"."""
    nodes, _ = graphql
    nodes["o/env"] = {**node("o/env"), "description": None}
    record = {"repository": {"url": "git+https://github.com/o/env.git"}, "description": "typed env"}
    asked = []
    monkeypatch.setattr(
        named.remote_search, "read_https", lambda url: asked.append(url) or json.dumps(record)
    )
    row = check(["@o/env-core", "env-core"]).admitted["@o/env-core"]
    assert (row["name"], row["description"]) == ("o/env", "typed env")
    assert asked == ["https://registry.npmjs.org/@o%2Fenv-core/latest"]


@pytest.mark.parametrize(
    "answer",
    [
        {"errors": [{"type": "NOT_FOUND", "path": ["r0"]}]},  # no data at all
        {"data": {"r0": None}, "errors": [{"type": "NOT_FOUND", "path": ["r0", "parent"]}]},
    ],
)
def test_only_a_not_found_of_the_alias_itself_means_missing(graphql, monkeypatch, answer):
    monkeypatch.setattr(github_batch, "answer", lambda _: answer)
    assert check(["o/a"]).settled() == set() and not disk("o/a", ".missing").exists()


def test_a_python_package_leads_to_its_repository(graphql, monkeypatch):
    nodes, _ = graphql
    nodes["conan-io/python-patch-ng"] = node("conan-io/python-patch-ng")
    project = {
        "projectKey": {"id": "github.com/conan-io/python-patch-ng"},
        "relationType": "SOURCE_REPO",
    }
    monkeypatch.setattr(named.deps_dev, "latest", lambda *_: {"relatedProjects": [project]})
    with disk_cache.run_scope():
        checked = named.check(["patch-ng"], "python")
        assert named.check(["patch-ng"], "rust") == named.live_names.NONE
        assert list(named.check(["patch-ng"]).admitted) == list(checked.admitted)
    assert names(named.resolve(["patch-ng"], [], False, checked)) == ["conan-io/python-patch-ng"]
