"""The package names that a project file states (pure). Hex and pub.dev files are in `hex_pub`.

A reader may raise on broken text; `package_mentions.manifest_names` catches it."""

import configparser
import json
import re
import tomllib
from typing import Any

SETUP_PY_NAME = re.compile(r"\bname\s*=\s*[\"']([\w.-]+)[\"']")
PRIVATE = "Private ::"
GO_MODULE = re.compile(r"(?m)^module\s+(\S+)")


def toml_names(text: str) -> list[Any]:
    """`pyproject.toml` (also of Poetry) and `Cargo.toml`."""
    data = tomllib.loads(text)
    if _is_never_published(data):
        return []  # a package of this name in the registry is somebody else's
    tables = (data.get("project"), (data.get("tool") or {}).get("poetry"), data.get("package"))
    return [table.get("name") for table in tables if isinstance(table, dict)]


def _is_never_published(data: dict[str, Any]) -> bool:
    """`publish = false` of Cargo, or the classifier with which PyPI refuses an upload."""
    if (data.get("package") or {}).get("publish") in (False, []):
        return True
    poetry = (data.get("tool") or {}).get("poetry") or {}
    stated = [table.get("classifiers") or [] for table in (data.get("project") or {}, poetry)]
    return any(str(entry).startswith(PRIVATE) for entries in stated for entry in entries)


def cfg_names(text: str) -> list[Any]:
    """`setup.cfg`."""
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(text)
    return [config.get("metadata", "name", fallback=None)]


def npm_names(text: str) -> list[Any]:
    """`package.json`; a private package is never published."""
    data = json.loads(text)
    return [] if data.get("private") else [data.get("name")]


def composer_names(text: str) -> list[Any]:
    """`composer.json`."""
    return [json.loads(text).get("name")]
