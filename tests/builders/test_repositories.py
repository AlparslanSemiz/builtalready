"""The file with the repositories of the dump: filter, write, read, download (no network)."""

import gzip
import hashlib
import pathlib
import subprocess

import pytest

from builtalready.builders import repositories
from builtalready.infra.net import Http, Unavailable
from tests.conftest import stops

ROWS = [
    (7, "o/big", "two\tparts\nhere", "a b", 50, "mit", "Go", "2026-01-02 10:00:00", True),
    (9, "o/small", "tiny", None, 12, None, None, None, None),
]


def test_rows_are_split_by_stars_and_the_same_rows_give_the_same_bytes(tmp_path):
    first, second = tmp_path / "1.tsv.gz", tmp_path / "2.tsv.gz"
    assert repositories.write(first, ROWS) == repositories.write(second, iter(ROWS)) == 2
    assert first.read_bytes() == second.read_bytes()
    assert list(repositories.rows(first, main_part=True)) == [
        (7, "o/big", "two parts here", "a b", 50, "mit", "Go", "2026-01-02", True)
    ]
    assert list(repositories.rows(first, main_part=False)) == [
        (9, "o/small", "tiny", "", 12, "", "", "", False)
    ]


@pytest.fixture
def published(tmp_path, monkeypatch):
    """The file is missing here; `body` is what was published."""
    target, body = tmp_path / "data" / "repositories.tsv.gz", gzip.compress(b"1\to/a")
    monkeypatch.setenv("BUILTALREADY_REPOSITORIES", str(target))
    monkeypatch.setattr(repositories, "SHA256", hashlib.sha256(body).hexdigest())
    return target, body


def test_the_file_comes_from_the_release_once_and_is_checked(published, monkeypatch, capsys):
    target, body = published
    calls = []

    def gh(*args, **_):
        calls.append(args)
        pathlib.Path(args[-1]).write_bytes(body)

    monkeypatch.setattr(repositories.github_cli, "is_installed", lambda: True)
    monkeypatch.setattr(repositories.github_cli, "gh", gh)
    assert repositories.ensure() == target and target.read_bytes() == body
    repositories.ensure()
    assert len(calls) == 1
    target.unlink()
    monkeypatch.setattr(repositories, "SHA256", "0" * 64)
    with stops(capsys, "SHA-256 differs"):
        repositories.ensure()
    assert list(target.parent.iterdir()) == []


def test_without_gh_it_comes_over_https_and_a_failure_names_the_other_way(
    published, monkeypatch, capsys
):
    target, body = published

    def not_logged_in(*_args, **_):
        raise subprocess.CalledProcessError(4, ["gh"])

    monkeypatch.setattr(repositories.github_cli, "is_installed", lambda: True)
    monkeypatch.setattr(repositories.github_cli, "gh", not_logged_in)
    monkeypatch.setattr(repositories, "fetch_bytes", lambda _url, max_: body)
    assert repositories.ensure().read_bytes() == body
    target.unlink()

    def absent(_url, max_):
        raise Unavailable("HTTP 404", None, Http(404))

    monkeypatch.setattr(repositories, "fetch_bytes", absent)
    with stops(capsys, "build-repositories"):
        repositories.ensure()


class FakeDuck:
    """A Hugging Face rate limit (429) on the first call, then success; keeps the queries run."""

    def __init__(self, errors):
        self.errors, self.queries = list(errors), []

    def execute(self, query):
        self.queries.append(query)
        if self.errors:
            raise self.errors.pop(0)
        target = query.rsplit("TO '", 1)[1].split("'", 1)[0]
        pathlib.Path(target).touch()  # fake COPY output


def test_filter_backs_off_on_429_skips_existing_files_and_stops_on_other_errors(
    tmp_path, monkeypatch
):
    sleeps = []
    monkeypatch.setattr(repositories, "sleep", sleeps.append)
    monkeypatch.setattr(repositories, "FILE_COUNT", 2)
    (tmp_path / "1.parquet").touch()  # an interrupted run: the existing file is skipped
    duck = FakeDuck([RuntimeError("HTTP 429 Too Many Requests")])
    repositories.filter_rows(duck, tmp_path, RuntimeError)
    assert sleeps == [repositories.BACKOFF, repositories.WAIT] and len(duck.queries) == 2
    assert "stars >= 50 OR (stars >= 10" in duck.queries[0] and (tmp_path / "0.parquet").exists()
    (tmp_path / "0.parquet").unlink()
    with pytest.raises(RuntimeError):
        repositories.filter_rows(FakeDuck([RuntimeError("HTTP 403")]), tmp_path, RuntimeError)
