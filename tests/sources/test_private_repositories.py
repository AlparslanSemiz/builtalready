"""A private repository that the user's login can see does not exist for a search: no text of it is
read and its row leaves, whatever public package or link named it."""

import json

import pytest

from builtalready.infra import disk_cache, net
from builtalready.infra.net import Unavailable
from builtalready.llm import judge
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_batch, github_files
from tests import factories

INTERNAL = "internal codename Falcon"


@pytest.fixture(name="asked")
def _asked(monkeypatch):
    """GitHub with one private repository; the paths that were asked for."""
    asked = []

    def github(path, param=None, raw=False):
        asked.append(path)
        if raw:
            return INTERNAL
        return json.dumps({"full_name": "corp/secret", "private": True, "description": INTERNAL})

    monkeypatch.setattr(remote_search, "github", github)
    monkeypatch.setattr(net, "is_installed", lambda: True)  # only a login sees private ones
    return asked


def test_the_row_leaves_and_its_readme_is_never_asked_for(asked):
    rows = {"corp/secret": factories.candidate("corp/secret", stars="?")}
    notes = {}
    assert enrich.enrich_all(rows, notes) == ["corp/secret"] and not rows
    assert INTERNAL not in str(notes)
    pool = [factories.candidate("corp/secret")]  # as if another step had kept it
    judge.read_readmes(pool)
    assert INTERNAL not in str(pool) and set(asked) == {"repos/corp/secret"}


@pytest.mark.parametrize("path", ["readme", "contents/docs/index.md"])
def test_no_file_of_it_can_be_read(asked, path):
    with pytest.raises(Unavailable) as caught:
        remote_search.read_github(f"repos/corp/secret/{path}", raw=True)
    assert enrich.is_not_found(caught.value) and asked == ["repos/corp/secret"]


def test_a_repository_that_was_closed_since_the_last_search_is_left_out(monkeypatch, tmp_path):
    """Its measures and README are on disk from the time when it was public."""
    state = {"private": False}

    def github(path, param=None, raw=False):
        return INTERNAL if raw else json.dumps({"full_name": "o/r", "private": state["private"]})

    monkeypatch.setattr(remote_search, "github", github)
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    with disk_cache.run_scope():
        remote_search.read_github("repos/o/r")
    state["private"] = True
    whole = {"data": {"r0": {"isPrivate": True}}}
    monkeypatch.setattr(github_batch, "answer", lambda _: whole)
    for path in ("contents/docs/x.md", "readme"):
        with disk_cache.run_scope(), pytest.raises(Unavailable):
            remote_search.read_github(f"repos/o/r/{path}", raw=True)
    with disk_cache.run_scope():  # the record is gone too
        pool = [factories.candidate("o/r")]
        judge.read_readmes(pool)
        assert INTERNAL not in str(pool) and github_batch.prefetch(["o/r"]) == {"o/r"}


def test_a_batched_answer_about_it_counts_as_not_found(monkeypatch):
    node = {"isPrivate": True, "readme": {"text": INTERNAL}}
    whole = {"data": {"r0": node}}
    assert github_batch.nodes(whole, ["corp/secret"]) == {"corp/secret": None}
    monkeypatch.setattr(github_batch, "answer", lambda _: whole)
    monkeypatch.setattr(github_files, "_is_off", lambda: False)
    assert github_files.read_nodes(["corp/secret"], "readme") == {"corp/secret": {}}
    for body in (None, "object { id }"):
        assert "isPrivate" in github_batch.query(["o/a"], body)
