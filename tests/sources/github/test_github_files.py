"""Small files of several repositories in one request."""

import pytest

from builtalready.sources.github import github_batch, github_files
from tests.fake_gh import fake_gh, files_node


@pytest.fixture
def persistent(tmp_path, monkeypatch):
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path / "repo")
    (tmp_path / "repo").mkdir()
    return tmp_path / "repo"


LINK = "packages/zod/README.md"  # what GraphQL gives for a symbolic link: its target, not the file


def test_small_files_of_several_repositories_come_in_one_request(persistent, monkeypatch):
    call = []
    nodes = {"o/a": files_node(f0="{}", f1=None), "o/b": None}
    fake_gh(monkeypatch, nodes, call, {"o/b": ("NOT_FOUND",)})
    names = ["o/a", "a-package-without-a-repository", "o/b"]
    files = github_files.read_files(names, ("package.json", "go.mod"))
    assert files == {"o/a": {"package.json": "{}"}, "o/b": {}} and len(call) == 1


def test_a_small_file_that_is_a_symbolic_link_is_absent():
    node = files_node(f0=(LINK, 0o120000), f1="# Guide")
    assert github_files.texts(node, ("docs/README.md", "docs/index.md")) == {
        "docs/index.md": "# Guide"
    }


def test_small_files_that_github_did_not_give_are_unread_not_empty(persistent, monkeypatch):
    call = []
    empty = files_node(f0=None)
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
