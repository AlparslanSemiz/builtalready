"""Reading TOML: packaged settings and lists, and file bytes that were read once."""

import stat
import tomllib
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"  # packaged settings, lists and schemas


def read_toml(path: str | Path) -> dict:
    """Read a TOML file: a relative path is looked up in the packaged data directory."""
    with (DATA / path).open("rb") as f:
        return tomllib.load(f)


def parse_toml(payload: bytes) -> dict:
    """Parse TOML from file bytes that were read once (hash and content come from the same
    bytes). Invalid UTF-8 or TOML raises `ValueError`."""
    return tomllib.loads(payload.decode("utf-8"))


def read_regular(path: Path, limit: int) -> bytes:
    """The bytes of a regular file of at most `limit` bytes. The type is checked before the
    file is opened (a FIFO would block) and the size before and during the read, so devices and
    huge files are not read. Raise `OSError` otherwise."""
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise OSError("not a regular file")
    if info.st_size > limit:
        raise OSError(f"larger than {limit // 1024} KB")
    with path.open("rb") as f:
        payload = f.read(limit + 1)
    if len(payload) > limit:
        raise OSError(f"larger than {limit // 1024} KB")
    return payload
