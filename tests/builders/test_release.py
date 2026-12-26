"""Prebuilt files: download, check and unpack (no network)."""

import gzip
import hashlib
import pathlib
import subprocess

import pytest

from builtalready.builders import release, repositories
from builtalready.infra.net import Http, Unavailable
from tests.conftest import stops

BODY = gzip.compress(b"1\to/a")
FILE = release.File("x.gz", hashlib.sha256(BODY).hexdigest(), 1)


@pytest.fixture
def gh(monkeypatch):
    """`gh` is installed and writes the published bytes; the list holds its calls."""
    calls: list[tuple[str, ...]] = []

    def run(*args, **_):
        calls.append(args)
        pathlib.Path(args[-1]).write_bytes(BODY)

    monkeypatch.setattr(release.github_cli, "is_installed", lambda: True)
    monkeypatch.setattr(release.github_cli, "gh", run)
    return calls


def test_a_file_is_checked_and_a_different_one_is_deleted(gh, tmp_path, capsys):
    target = tmp_path / "new" / "x.gz"
    release.fetch(FILE, target)
    assert target.read_bytes() == BODY and release.RELEASE in gh[0]
    target.unlink()
    with stops(capsys, "SHA-256 differs"):
        release.fetch(FILE._replace(sha256="0" * 64), target)
    assert list(target.parent.iterdir()) == []


def test_without_a_login_it_comes_over_https(gh, tmp_path, monkeypatch):
    def not_logged_in(*_args, **_):
        raise subprocess.CalledProcessError(4, ["gh"])

    monkeypatch.setattr(release.github_cli, "gh", not_logged_in)
    monkeypatch.setattr(
        release, "fetch_bytes", lambda url, size_max: BODY if "x.gz" in url else b""
    )
    release.fetch(FILE, tmp_path / "x.gz")
    assert (tmp_path / "x.gz").read_bytes() == BODY


def test_the_repositories_are_downloaded_once_and_a_failure_names_the_other_way(
    tmp_path, monkeypatch, capsys
):
    target, asked = tmp_path / "repositories.tsv.gz", []
    monkeypatch.setenv("BUILTALREADY_REPOSITORIES", str(target))
    monkeypatch.setattr(release, "fetch", lambda file, path: asked.append(file) or path.touch())
    assert repositories.ensure() == repositories.ensure() == target and len(asked) == 1
    target.unlink()

    def absent(*_):
        raise Unavailable("HTTP 404", None, Http(404))

    monkeypatch.setattr(release, "fetch", absent)
    with stops(capsys, "build-repositories"):
        repositories.ensure()
