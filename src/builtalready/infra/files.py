"""Reading TOML: packaged settings and lists, and file bytes that were read once."""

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
