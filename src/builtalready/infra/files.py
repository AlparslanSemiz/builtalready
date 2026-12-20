"""Reading TOML (packaged settings and lists, and file bytes that were read once), opening a
local file without following a link, and writing a file atomically."""

import errno
import os
import stat
import tempfile
import tomllib
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"  # packaged settings, lists and schemas
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)  # POSIX only
BINARY = getattr(os, "O_BINARY", 0)  # Windows only: the text layer above translates line ends


def read_toml(path: str | Path) -> dict:
    """Read a TOML file: a relative path is looked up in the packaged data directory."""
    with (DATA / path).open("rb") as f:
        return tomllib.load(f)


def parse_toml(payload: bytes) -> dict:
    """Parse TOML from file bytes that were read once (hash and content come from the same
    bytes). Invalid UTF-8 or TOML raises `ValueError`."""
    return tomllib.loads(payload.decode("utf-8"))


def open_no_link(path: Path, flags: int, mode: int = 0o600) -> int:
    """`os.open` that refuses a symbolic link at `path` (`OSError`). POSIX: `O_NOFOLLOW`, in the
    same call as the open, so no link is ever followed. Windows has no such flag: a link or
    junction that is there at the moment of a check right before the open is refused, but one
    put there in the instant between the check and the open is followed."""
    if not NOFOLLOW and (path.is_symlink() or path.is_junction()):
        raise OSError(errno.ELOOP, "a link is not followed", str(path))
    return os.open(path, flags | NOFOLLOW | BINARY, mode)


def write_atomic(path: Path, payload: bytes) -> None:
    """Write `payload` to a temporary file next to `path`, then rename it into place: a reader
    sees the old file or the new one, never a part. A link at `path` is followed, so the link
    stays and its target gets the bytes; a file keeps its permissions. Raise `OSError`."""
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
    descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(payload)
        temp.chmod(mode)
        temp.replace(target)
    except OSError:
        temp.unlink(missing_ok=True)
        raise


def read_regular(path: Path, limit: int, follow: bool = True) -> bytes:
    """The bytes of a regular file of at most `limit` bytes. The type is checked before the
    file is opened (a FIFO would block) and the size before and during the read, so devices and
    huge files are not read. `follow=False` opens it with `open_no_link`: a link at the last
    component is refused. Raise `OSError` otherwise."""
    info = path.stat() if follow else path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise OSError("not a regular file")
    if info.st_size > limit:
        raise OSError(f"larger than {limit // 1024} KB")
    opened = os.open(path, os.O_RDONLY | BINARY) if follow else open_no_link(path, os.O_RDONLY)
    with os.fdopen(opened, "rb") as f:
        payload = f.read(limit + 1)
    if len(payload) > limit:
        raise OSError(f"larger than {limit // 1024} KB")
    return payload
