"""The model's `owner/name` guesses that the local catalogs lack are read live in the batched
GraphQL request (a fake `gh` here): a confirmed repository that passes the gate stands where the
model named it and is not swapped for a namesake; a refused or missing one is dropped and is not
"unverified"; with nothing unmatched no request goes out; with the batched read off the old way
stays."""

import json
import re
import subprocess

import pytest

from builtalready.infra import disk_cache, net
from builtalready.llm import expansion, named, need_spec
from builtalready.search import pipeline
from builtalready.sources import github_batch

RECENT, OLD = "2026-12-01T00:00:00Z", "2020-01-01T00:00:00Z"
NEED = "I need a web server that gets TLS certificates on its own"


def node(name, parent=None, stars=500, pushed=RECENT):
    """A GraphQL repository node; with `parent` a fork."""
    return {"nameWithOwner": name, "url": f"https://github.com/{name}", "description": "web server",
            "stargazerCount": stars, "pushedAt": pushed, "isArchived": False,
            "isFork": parent is not None, "parent": parent,
            "issues": {"totalCount": 0}, "pullRequests": {"totalCount": 0}}  # fmt: skip


DEAD_PARENT = {"nameWithOwner": "caddyserver/caddy", "pushedAt": OLD, "isArchived": False}
LIVE_PARENT = DEAD_PARENT | {"pushedAt": "2026-12-10T00:00:00Z"}


@pytest.fixture
def graphql(with_model, tmp_path, monkeypatch):
    """The batched read is on (disk directory, `gh` present); GitHub answers from `nodes` (a name
    that is absent is NOT_FOUND). Returns (nodes, the queries sent)."""
    (tmp_path / "repos").mkdir()
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path / "repos")
    monkeypatch.setattr(net, "is_installed", lambda: True)
    nodes, queries = {}, []

    def gh(*arg, **_):
        queries.append(arg[-1])
        asked = re.findall(r'repository\(owner: "([^"]+)", name: "([^"]+)"\)', arg[-1])
        data = {f"r{i}": nodes.get(f"{owner}/{name}") for i, (owner, name) in enumerate(asked)}
        output = json.dumps({"data": data})
        if None in data.values():  # as `gh` does on a partial error
            raise subprocess.CalledProcessError(1, ["gh"], output=output, stderr="NOT_FOUND")
        return output

    monkeypatch.setattr(github_batch.github_cli, "gh", gh)
    return nodes, queries


def names(found):
    return [candidate["name"] for candidate in found]


def test_a_maintained_fork_is_not_swapped_for_its_namesake(graphql):
    nodes, queries = graphql
    nodes["fork/caddy"] = node("fork/caddy", DEAD_PARENT)
    nodes["stale/caddy"] = node("stale/caddy", LIVE_PARENT)
    guesses = ["stale/caddy", "fork/caddy"]
    assert names(need_spec.resolve_names(guesses, [], True)) == ["caddyserver/caddy"]  # old way
    with disk_cache.run_scope():
        checked = named.check([*guesses, "wrong/caddy"])
    found = named.resolve(guesses, [], True, checked)
    # the stale fork is refused, not retried by its bare name; the maintained one stands
    assert names(found) == ["fork/caddy"] and found[0]["stars"] == 500
    assert list(checked.refused) == ["stale/caddy"] and len(queries) == 1
    # a guess that GitHub does not have is not confirmed: it is still tried by its bare name
    assert names(named.resolve(["wrong/caddy"], [], True, checked)) == ["caddyserver/caddy"]


def test_a_quick_search_keeps_a_confirmed_guess_and_does_not_list_a_404(graphql):
    nodes, queries = graphql
    nodes["fork/caddy"] = node("fork/caddy", DEAD_PARENT)
    suggestion = {"queries": [], "names": ["fork/caddy", "o/made-up", "caddy", "other/tool"]}
    s = {"query": NEED, "candidates": [], "sources_checked": ["hn"], "unavailable": {},
         "not_applicable": {}}  # fmt: skip
    nodes["other/tool"] = node("other/tool", stars=3)  # refused: under 10 stars
    expansion.expand(NEED, lambda q: s, lambda prompt: suggestion)
    pipeline._unresolved(s)  # pyright: ignore[reportPrivateUsage]
    assert names(s["candidates"]) == ["fork/caddy", "caddyserver/caddy"]
    assert s["candidates"][0]["sources"] == ["model-name"]
    assert "unresolved_names" not in s and len(queries) == 1  # GitHub answered for all three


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
    with disk_cache.run_scope():
        checked = named.check(["fork/caddy"])
    assert checked == named.live_names.NONE
    found = named.resolve(["fork/caddy", "caddy"], [], True, checked)
    assert names(found) == names(need_spec.resolve_names(["fork/caddy", "caddy"], [], True))
    assert names(found) == ["caddyserver/caddy"]


def test_a_disk_record_without_the_fork_fields_is_read_again(graphql):
    """Measures written before the fork fields were fetched do not reach the gate as "no fork"."""
    nodes, queries = graphql
    nodes["fork/caddy"] = node("fork/caddy", LIVE_PARENT)
    old = json.dumps({"full_name": "fork/caddy", "stargazers_count": 500, "pushed_at": RECENT})
    github_batch.persistent("repos/fork/caddy", False, lambda: old)
    with disk_cache.run_scope():
        checked = named.check(["fork/caddy"])
    assert list(checked.refused) == ["fork/caddy"] and len(queries) == 1
