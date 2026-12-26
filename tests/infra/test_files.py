"""`infra.files`: links are refused where a file is opened and kept where one is rewritten."""

import errno
import os

import pytest

from builtalready.infra import disk_cache, files
from tests.platforms import POSIX_MODES, WINDOWS


@pytest.mark.skipif(not WINDOWS, reason="junctions are a Windows thing")
def test_a_junction_is_refused_like_a_link(tmp_path):
    """A junction needs no special rights, so anyone can put one where a file is expected."""
    import _winapi

    (tmp_path / "elsewhere").mkdir()
    _winapi.CreateJunction(str(tmp_path / "elsewhere"), str(tmp_path / "record"))
    with pytest.raises(OSError, match="a link is not followed") as error:
        files.open_no_link(tmp_path / "record", os.O_RDONLY)
    assert error.value.errno == errno.ELOOP


def test_rewriting_through_a_link_keeps_the_link_and_changes_its_target(tmp_path):
    """A `.claude/settings.json` that links into a dotfiles folder stays a link."""
    target = tmp_path / "dotfiles.json"
    target.write_bytes(b"old")
    link = tmp_path / "project" / "settings.json"
    link.parent.mkdir()
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("a symbolic link needs extra rights here")
    files.write_atomic(link, b"new")
    assert link.is_symlink() and target.read_bytes() == b"new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dotfiles.json", "project"]  # no temp


@POSIX_MODES
@pytest.mark.parametrize("mode", [0o600, 0o640])
def test_a_rewritten_file_keeps_its_permissions(tmp_path, mode):
    path = tmp_path / "settings.json"
    path.write_bytes(b"old")
    path.chmod(mode)
    files.write_atomic(path, b"new")
    assert path.stat().st_mode & 0o777 == mode


@POSIX_MODES
def test_a_new_file_is_readable_by_others(tmp_path):
    files.write_atomic(tmp_path / "sub" / "new.json", b"x")
    assert (tmp_path / "sub" / "new.json").stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("follow", [True, False])
def test_a_file_at_the_size_limit_is_read_and_a_larger_one_is_not(tmp_path, follow):
    path = tmp_path / "f"
    path.write_bytes(b"x" * 2048)
    assert files.read_regular(path, 2048, follow) == b"x" * 2048
    with pytest.raises(OSError, match="larger than 1 KB"):
        files.read_regular(path, 2047, follow)


def test_only_a_regular_file_is_read(tmp_path):
    with pytest.raises(OSError, match="not a regular file"):
        files.read_regular(tmp_path, 1024)


@pytest.mark.parametrize(
    ("error", "kept"),
    [
        (OSError(errno.EIO, "read error"), False),
        (FileNotFoundError(errno.ENOENT, "pruned by another run"), True),
        (PermissionError(errno.EACCES, "denied"), WINDOWS),  # there: being replaced
    ],
)
def test_an_unreadable_cache_record_is_deleted_unless_it_is_being_replaced(
    tmp_path, monkeypatch, error, kept
):
    record = tmp_path / "record.json"
    record.write_text("{}", encoding="utf-8")

    def cannot_open(*_args):
        raise error

    monkeypatch.setattr(disk_cache, "open_no_link", cannot_open)
    assert disk_cache.read(record, 60) is None
    assert record.exists() is kept
