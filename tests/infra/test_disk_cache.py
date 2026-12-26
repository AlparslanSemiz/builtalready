"""The disk cache (`disk_cache.read`, `write` and `prune`; Homebrew, models and GitHub use the
same path). A disk error does not fail the run, a broken record is deleted and downloaded again,
a date in the future is stale, a non-JSON answer and a search that GitHub reports as incomplete
are not cached, expired and unfinished records are deleted at start, and the cap is kept. The
key of the GitHub cache is path and parameters, a record older than `TTL` comes from the
network, links are not followed and errors are not stored."""

import json
import os
import threading
import time

import pytest

from builtalready.infra import disk_cache, net
from builtalready.infra.net import Unavailable
from builtalready.sources.registries import homebrew
from tests.platforms import POSIX_MODES, WINDOWS

RECORD = [["tmux", "Terminal multiplexer", "tmux/tmux", 5, "formula", None, "", False]]


def no_network():
    raise Unavailable("no network")


@pytest.fixture(name="directory")
def _directory(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache" / "builtalready/cache"


@POSIX_MODES
def test_an_unwritable_cache_does_not_fail_the_run_and_returns_a_note(directory):
    directory.mkdir(parents=True)
    directory.chmod(0o500)
    try:
        assert homebrew.cached("brew", lambda: RECORD) == (
            RECORD,
            "could not write the cache (PermissionError)",
        )
    finally:
        directory.chmod(0o700)


def test_a_directory_at_the_record_path_is_a_miss_and_the_write_returns_a_note(directory):
    (directory / "brew.json").mkdir(parents=True)
    records, remark = homebrew.cached("brew", lambda: RECORD)
    assert records == RECORD and remark and "could not write the cache" in remark


def test_a_non_utf8_record_is_deleted_and_downloaded_again(directory):
    directory.mkdir(parents=True)
    (directory / "brew.json").write_bytes(b"\xff\xfe[]")
    with pytest.raises(Unavailable):
        homebrew.cached("brew", no_network)
    assert not (directory / "brew.json").exists()  # the broken record was deleted
    assert homebrew.cached("brew", lambda: RECORD) == (RECORD, None)
    assert homebrew.cached("brew", no_network) == (RECORD, None)


def test_a_record_dated_in_the_future_is_stale(directory):
    assert homebrew.cached("brew", lambda: RECORD) == (RECORD, None)
    future = time.time() + 10 * 365 * homebrew.DAY
    os.utime(directory / "brew.json", (future, future))
    assert disk_cache.read(directory / "brew.json", None) is None
    assert homebrew.cached("brew", lambda: [["new"]]) == ([["new"]], None)  # downloaded again


def test_concurrent_writes_leave_no_partial_file(directory):
    errors: list[Exception] = []

    def write(n):
        try:
            for _ in range(30):
                homebrew.cached(f"shared{n % 2}", lambda: RECORD * 50)
                os.utime(directory / f"shared{n % 2}.json", (0, 0))  # write again in the next round
        except (OSError, ValueError, Unavailable) as error:  # a thread error must not get lost
            errors.append(error)

    jobs = [threading.Thread(target=write, args=(n,)) for n in range(4)]
    for i in jobs:
        i.start()
    for i in jobs:
        i.join()
    assert errors == [] and not list(directory.glob(".write-*"))
    assert WINDOWS or directory.stat().st_mode & 0o777 == 0o700  # no POSIX modes on Windows


def _fake_github(monkeypatch, answer):
    call = []

    def github(path, param=None, raw=False):
        call.append(path)
        return answer

    monkeypatch.setattr(net, "github", github)
    return call


def test_a_non_json_answer_is_not_cached(monkeypatch, tmp_path):
    call = _fake_github(monkeypatch, '{"items": [')
    with disk_cache.enabled(tmp_path / "gh"):
        disk_cache.github("search/repositories", {"q": "x"})
        disk_cache.github("search/repositories", {"q": "x"})
    assert len(call) == 2 and not list((tmp_path / "gh").glob("*.txt"))


def test_an_incomplete_search_is_not_cached_and_an_old_one_is_deleted(monkeypatch, tmp_path):
    """`incomplete_results: true` (GitHub could not finish the search) is not written to disk.
    An incomplete record written earlier is a miss and is deleted, so the retry of the exam goes
    to the network."""
    missing = '{"incomplete_results": true, "items": []}'
    call = _fake_github(monkeypatch, missing)
    with disk_cache.enabled(tmp_path / "gh") as counter:
        disk_cache.github("search/repositories", {"q": "x"})
        disk_cache.github("search/repositories", {"q": "x"})
    assert len(call) == 2 and counter["disk"] == 0 and not list((tmp_path / "gh").glob("*.txt"))
    _fake_github(monkeypatch, '{"incomplete_results": false, "items": []}')
    with disk_cache.enabled(tmp_path / "gh"):
        disk_cache.github("search/repositories", {"q": "x"})
    (record,) = (tmp_path / "gh").glob("*.txt")
    record.write_text(missing, encoding="utf-8")  # an incomplete record from an older version
    with disk_cache.enabled(tmp_path / "gh") as counter:
        disk_cache.github("search/repositories", {"q": "x"})
    assert counter == {"disk": 0, "network": 1, "unwritable": 0} and "false" in record.read_text()


def test_a_broken_disk_record_is_deleted_and_read_again_from_the_network(monkeypatch, tmp_path):
    call = _fake_github(monkeypatch, '{"items": []}')
    with disk_cache.enabled(tmp_path / "gh"):
        disk_cache.github("repos/o/r")
    (record,) = (tmp_path / "gh").glob("*.txt")
    record.write_text('{"items": [', encoding="utf-8")  # a cut-off body
    with disk_cache.enabled(tmp_path / "gh") as counter:
        assert disk_cache.github("repos/o/r") == '{"items": []}'
    assert len(call) == 2 and counter["network"] == 1 and record.read_text() == '{"items": []}'


def test_at_start_old_partial_and_over_cap_records_are_deleted(tmp_path, monkeypatch):
    directory, now = tmp_path / "gh", time.time()
    directory.mkdir()
    files = {
        "old.txt": now - disk_cache.TTL - 10,
        "future.txt": now + 3600,
        ".write-partial.tmp": now - disk_cache.PARTIAL_AGE - 10,
        ".write-running.tmp": now,  # another run is writing it now: not touched
        "a.txt": now - 300,
        "b.txt": now - 200,
        "c.txt": now - 100,
    }
    for name, clock in files.items():
        (directory / name).write_text("x" * 10, encoding="utf-8")
        os.utime(directory / name, (clock, clock))
    monkeypatch.setattr(disk_cache, "DISK_MAX", 25)  # three records are 30 bytes: the oldest goes
    with disk_cache.enabled(directory):
        pass
    assert sorted(p.name for p in directory.iterdir()) == [".write-running.tmp", "b.txt", "c.txt"]


@pytest.fixture
def requests(monkeypatch):
    """A fake `net.github` under the disk cache: the paths it was asked; "broken" fails."""
    asked = []

    def github(path, param=None, raw=False):
        asked.append(path)
        if path == "broken":
            raise Unavailable("no network")
        return json.dumps([path, param, raw])

    monkeypatch.setattr(net, "github", github)
    return asked


def test_a_cached_github_answer_comes_from_disk_the_second_time(tmp_path, requests):
    with disk_cache.enabled(tmp_path / "gh") as counter:
        first, second = (disk_cache.github("a", {"q": 1}) for _ in range(2))
    assert first == second == json.dumps(["a", {"q": 1}, False])
    assert requests == ["a"] and counter["disk"] == 1


def test_a_github_error_is_not_stored(tmp_path, requests):
    with disk_cache.enabled(tmp_path / "gh"):
        for _ in range(2):
            with pytest.raises(Unavailable):
                disk_cache.github("broken")
    assert requests == ["broken", "broken"] and not list(tmp_path.glob("gh/*"))


def test_a_link_in_place_of_a_github_record_is_not_followed(tmp_path, requests):
    with disk_cache.enabled(tmp_path / "gh"):
        disk_cache.github("a")
        (record,) = (tmp_path / "gh").iterdir()
        (other := tmp_path / "other").write_text('"FAKE"', encoding="utf-8")
        record.unlink()
        record.symlink_to(other)
        assert disk_cache.github("a") == json.dumps(["a", None, False])
    assert requests == ["a", "a"]


def test_a_github_cache_directory_that_cannot_be_made_is_counted_and_not_fatal(tmp_path, requests):
    (tmp_path / "file").write_text("", encoding="utf-8")
    with disk_cache.enabled(tmp_path / "file" / "sub") as counter:
        assert disk_cache.github("b") == json.dumps(["b", None, False])
    assert counter["unwritable"] == 1


def test_outside_its_block_the_github_disk_cache_is_off(tmp_path, requests):
    with disk_cache.enabled(tmp_path / "gh"):
        disk_cache.github("a")
    disk_cache.github("a")
    assert requests == ["a", "a"]


def test_github_cache_keeps_a_record_per_parameters_and_refreshes_a_stale_one(
    tmp_path, monkeypatch
):
    """The same path with another query is another record. A record older than `TTL` is
    refreshed from the network; a newer one comes from disk."""
    monkeypatch.setattr(net, "github", lambda path, param=None, raw=False: json.dumps(param))
    with disk_cache.enabled(tmp_path / "gh") as counter:
        assert disk_cache.github("search", {"q": 1}) != disk_cache.github("search", {"q": 2})
        assert counter["network"] == 2 and len(list((tmp_path / "gh").iterdir())) == 2
        record = next((tmp_path / "gh").iterdir())
        for age, source in ((disk_cache.TTL - 86400, "disk"), (disk_cache.TTL + 86400, "network")):
            clock = time.time() - age
            os.utime(record, (clock, clock))
            before = counter[source]
            for q in (1, 2):  # one of them is the aged record
                disk_cache.github("search", {"q": q})
            assert counter[source] > before, source


def test_run_memory_is_shared_by_nested_and_concurrent_blocks_and_closes_with_the_last():
    """A enters, B enters, A exits (the memory stays open for B), B exits (closed). A nested
    block shares the same memory. (Once the memory stayed open for good when B exited.)"""
    call = []

    def fetch():
        call.append(1)
        return "x"

    a, b = disk_cache.run_scope(), disk_cache.run_scope()
    a.__enter__()
    b.__enter__()
    with disk_cache.run_scope():
        disk_cache.once("k", fetch)
    a.__exit__(None, None, None)
    disk_cache.once("k", fetch)
    assert len(call) == 1  # B is open: the memory stays
    b.__exit__(None, None, None)
    disk_cache.once("k", fetch)
    disk_cache.once("k", fetch)
    assert len(call) == 3 and disk_cache.RUN.memory is None


def test_a_batch_answer_does_not_replace_a_read_that_is_still_running():
    """Those who wait for the read and those who come later get the same answer."""

    def fetch():
        disk_cache.put("k", "batch", replace=True)
        return "read"

    with disk_cache.run_scope():
        assert disk_cache.once("k", fetch) == "read"
        assert disk_cache.peek("k") == "read"
        disk_cache.put("k", "batch", replace=True)  # finished: the fuller record counts
        assert disk_cache.peek("k") == "batch"


def test_cap_is_kept_while_writing_and_the_directory_is_scanned_only_on_overflow(
    tmp_path, monkeypatch
):
    """Answers written to the open cache stay under the cap (it used to be pruned only at start).
    The directory is scanned only when the budget is passed, not on every write."""
    monkeypatch.setattr(net, "github", lambda path, param=None, raw=False: json.dumps("a" * 990))
    monkeypatch.setattr(disk_cache, "DISK_MAX", 10_000)
    scanned, original = [], disk_cache.prune
    monkeypatch.setattr(disk_cache, "prune", lambda *a: scanned.append(1) or original(*a))
    with disk_cache.enabled(tmp_path / "gh"):
        for i in range(60):
            disk_cache.github(f"repos/o/r{i}")
            total = sum(p.stat().st_size for p in (tmp_path / "gh").iterdir())
            assert total <= disk_cache.DISK_MAX, i
    assert 1 < len(scanned) <= 60 // 2


def test_pruning_keeps_the_reservation_of_a_pending_write(tmp_path, monkeypatch):
    """A reserved its space but has not written yet. The reservation of B triggers pruning: the
    reservation of A is not lost and the total on disk stays under the cap (it used to reach 110
    bytes under a cap of 100)."""
    size = {"repos/o/a": 60, "repos/o/b": 50}
    monkeypatch.setattr(net, "github", lambda path, *_a, **_k: json.dumps("a" * (size[path] - 2)))
    monkeypatch.setattr(disk_cache, "DISK_MAX", 100)
    original, a_writing, b_done = disk_cache.write, threading.Event(), threading.Event()

    def write(path, text):
        if len(text) == 60:  # A waits for B (if the lock holds B back, the wait times out)
            a_writing.set()
            b_done.wait(0.5)
        return original(path, text)

    monkeypatch.setattr(disk_cache, "write", write)
    with disk_cache.enabled(tmp_path / "gh"):
        a = threading.Thread(target=disk_cache.github, args=("repos/o/a",))
        a.start()
        a_writing.wait(2)
        b = threading.Thread(target=lambda: disk_cache.github("repos/o/b") and b_done.set())
        b.start()
        a.join(5)
        b.join(5)
    total = sum(p.stat().st_size for p in (tmp_path / "gh").iterdir())
    assert total <= disk_cache.DISK_MAX


def test_unfinished_writes_are_deleted_in_every_directory_on_write_and_on_read(tmp_path):
    now = time.time()
    for lower in ("model", "root"):
        (tmp_path / lower).mkdir()
        for name, age in ((".write-old.tmp", disk_cache.PARTIAL_AGE + 10), (".write-new.tmp", 0)):
            (tmp_path / lower / name).write_text("x", encoding="utf-8")
            os.utime(tmp_path / lower / name, (now - age, now - age))
    disk_cache.write(tmp_path / "model" / "k.json", "{}")  # a write
    assert disk_cache.read(tmp_path / "root" / "missing.json", None) is None  # a read
    for lower in ("model", "root"):
        assert not (tmp_path / lower / ".write-old.tmp").exists(), lower
        assert (tmp_path / lower / ".write-new.tmp").exists(), lower  # another run is writing


@pytest.mark.parametrize(
    ("error", "stays"),
    [(FileNotFoundError, True), (PermissionError, WINDOWS)],  # POSIX: an unreadable record goes
)
def test_a_record_deleted_or_replaced_while_opening_is_a_miss_and_stays(
    tmp_path, monkeypatch, error, stays
):
    """If pruning or another run deletes the record between `lstat` and opening it, or (Windows)
    another run replaces it, it is a miss and what is there is not deleted. On POSIX a record
    that cannot be opened for another reason is deleted."""
    path = tmp_path / "k.json"
    path.write_text("{}", encoding="utf-8")
    original = os.open

    def deleted_while_opening(name, *a, **k):
        if name == path:
            raise error(name)
        return original(name, *a, **k)

    monkeypatch.setattr(disk_cache.os, "open", deleted_while_opening)
    assert disk_cache.read(path, None) is None and path.exists() == stays


def test_a_text_comes_back_from_the_cache_as_it_was_written(tmp_path):
    """A README with Windows line ends: on Windows every line became a paragraph of its own, and
    the judge read other evidence in the second run than in the first."""
    text = "# tool\r\nline one\r\nline two\n\nend\r"
    assert disk_cache.write(tmp_path / "x", text) == ""
    record = disk_cache.read(tmp_path / "x", None)
    assert record and record[0] == text
