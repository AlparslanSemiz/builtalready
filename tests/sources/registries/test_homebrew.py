"""Package manager cache: daily renewal, stale without a network, unavailable after 30 days."""

import os

import pytest

from builtalready.core import candidate_rows
from builtalready.core.install import brew_search
from builtalready.core.install.brew_search import BrewRecord
from builtalready.infra.net import Unavailable
from builtalready.sources.registries import homebrew

RECORD = [["tmux", "Terminal multiplexer", "tmux/tmux", 5, "formula", None, "ISC", False]]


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

    def fetch(url, size_max=None):
        limits.append(size_max)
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
    long = BrewRecord("x", "a" * 5000, "o/r", 1, "formula", None)
    assert len(brew_search.brew_candidate(long, 1)["text"]) <= candidate_rows.DESCRIPTION_MAX + 2


def test_the_index_file_of_an_older_version_is_neither_read_nor_changed(directory, monkeypatch):
    """Its five-field records stay for that version, so going back to it still works."""
    directory.mkdir(parents=True)
    older = directory / "brew.json"
    older.write_text('[["likec4", "Architecture tool", null, 70, "formula"]]', encoding="utf-8")
    monkeypatch.setattr(homebrew, "download_brew", lambda: RECORD)
    records, note = homebrew._brew_index.__wrapped__()  # the tests stub `brew_index`
    assert records == [BrewRecord(*RECORD[0])] and note is None
    assert older.read_text(encoding="utf-8").startswith('[["likec4"')


def test_the_source_package_is_read_only_from_a_registry_release_file():
    read = brew_search.source_package
    assert read("https://registry.npmjs.org/@fission-ai/openspec/-/openspec-2.3.0.tgz") == (
        "npm:@fission-ai/openspec"
    )
    assert read("https://files.pythonhosted.org/packages/8e/25/pydantic-2.14.4.tar.gz") == (
        "pypi:pydantic"
    )
    assert read("https://files.pythonhosted.org/packages/8e/25/pydantic_ai_pax-0.1.tar.gz") == (
        "pypi:pydantic-ai-pax"
    )
    assert read("https://static.crates.io/crates/ripgrep/ripgrep-14.0.0.crate") == "cargo:ripgrep"
    assert read("https://example.com/registry.npmjs.org/a/-/a-1.tgz") is None
    assert read("https://files.pythonhosted.org/packages/8e/25/foo-1.0.0-1.tar.gz") is None


def test_a_failed_download_is_not_repeated_by_every_caller(web, monkeypatch):
    tries = []

    def broken(*_):
        tries.append(1)
        raise Unavailable("timeout")

    monkeypatch.setattr(homebrew, "cached", broken)
    for _ in range(3):
        with pytest.raises(Unavailable, match="timeout"):
            homebrew.brew_index()
    assert len(tries) == 1
