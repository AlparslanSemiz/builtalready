"""Reading TOML (packaged settings and lists, and file bytes that were read once) and opening a
local file without following a link."""

import errno
import os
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
