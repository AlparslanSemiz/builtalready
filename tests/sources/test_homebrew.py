"""Package manager cache: daily renewal, stale without a network, unavailable after 30 days."""

import os

import pytest

from builtalready.core import packages, parsing
from builtalready.infra.net import Unavailable
from builtalready.sources import homebrew

RECORD = [["tmux", "Terminal multiplexer", "tmux/tmux", 5, "formula"]]


def no_network():
    raise Unavailable("no network")


@pytest.fixture(name="directory")
def _directory(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    return tmp_path / "builtalready/cache"


def test_a_fresh_cache_is_not_downloaded_again_a_stale_one_serves_without_a_network(directory):
    with pytest.raises(Unavailable):
        homebrew.cached("brew", no_network)  # no cache and no network
    assert homebrew.cached("brew", lambda: RECORD) == (RECORD, None)
    assert (directory / "brew.json").exists()
    assert homebrew.cached("brew", no_network) == (RECORD, None)  # fresher than a day: no download
    file = directory / "brew.json"
    now = file.stat().st_mtime
    os.utime(file, (now - 3 * homebrew.DAY, now - 3 * homebrew.DAY))
    stale = (RECORD, "stale: 3 days (could not be refreshed)")
    assert homebrew.cached("brew", no_network) == stale
    os.utime(file, (now - 31 * homebrew.DAY, now - 31 * homebrew.DAY))
    with pytest.raises(Unavailable):
        homebrew.cached("brew", no_network)


def test_a_broken_cache_is_unavailable(directory):
    directory.mkdir(parents=True)
    (directory / "brew.json").write_text("{broken", encoding="utf-8")
    os.utime(directory / "brew.json")
    with pytest.raises(Unavailable):
        homebrew.cached("brew", no_network)


def test_the_brew_index_is_downloaded_with_an_explicit_64_mb_limit(monkeypatch):
    """formula.json is about 33 MB: with the default 2 MB limit Homebrew would silently drop out."""
    limits = []

    def fetch(url, max_=None):
        limits.append(max_)
        return '{"items": []}' if "analytics" in url else "[]"

    monkeypatch.setattr(homebrew, "fetch", fetch)
    assert homebrew.download_brew() == []
    assert limits == [64 * 1024 * 1024] * len(homebrew.BREW_FILES)


def test_a_fresh_but_broken_cache_is_downloaded_again_once(directory):
    directory.mkdir(parents=True)
    (directory / "brew.json").write_text("{broken", encoding="utf-8")
    assert homebrew.cached("brew", lambda: RECORD) == (RECORD, None)
    assert homebrew.cached("brew", no_network) == (RECORD, None)  # the new one was written


def test_a_long_description_stays_within_the_github_description_limit():
    long = ["x", "a" * 5000, "o/r", 1, "formula"]
    assert len(packages.brew_candidate(long, 1)["text"]) <= parsing.DESCRIPTION_MAX + 2
