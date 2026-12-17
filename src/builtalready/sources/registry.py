"""The registry: what your project already knows about tools.

`BUILTALREADY_REGISTRY` names a TOML file with the tools you use, try or have rejected
(`[[tools]]`), the parts you built yourself (`[[in_house]]`) and extra lists to scan
(`[[sources]]`); see docs/registry.md. Without it there are only the sources that ship with the
package."""

import os
import tomllib
from pathlib import Path
from typing import Any

from builtalready.core.github_urls import repo_name
from builtalready.infra import json_schema
from builtalready.infra.files import parse_toml, read_toml

VARIABLE, BUNDLED = "BUILTALREADY_REGISTRY", "sources.toml"
Registry = dict[str, list[dict[str, Any]]]  # "sources", "tools", "in_house"


def load() -> Registry:
    """The bundled sources plus your own file, if there is one."""
    data: Registry = {"sources": read_toml(BUNDLED)["sources"], "tools": [], "in_house": []}
    if path := os.environ.get(VARIABLE):
        own = _read_own(Path(path))
        data = {part: [*entries, *own.get(part, [])] for part, entries in data.items()}
    return data


def _read_own(path: Path) -> Registry:
    """Your registry file; a file that cannot be read or breaks the schema ends the run."""
    try:
        data = parse_toml(path.read_bytes())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise SystemExit(f"builtalready: cannot read the registry {path}: {error}") from error
    if problems := json_schema.validator("registry")(data):
        raise SystemExit(
            f"builtalready: the registry {path} is malformed: {'; '.join(problems[:3])}"
        )
    return data


def key(url: str) -> str:
    """Matching key of an address: `owner/name` in lower case for a GitHub repository, else the
    address itself."""
    repo = repo_name(url)
    return repo.lower() if repo else url.lower().rstrip("/")


def record_state(data: Registry) -> dict[str, str]:
    """{matching key: status}, for a rejected tool with the reason ("rejected: needs Java")."""
    return {
        key(t["url"]): f"rejected: {t['note']}" if t["status"] == "rejected" else t["status"]
        for t in data["tools"]
    }


def areas(source: dict[str, Any]) -> list[str]:
    """The areas of a source: one name or a list; `general` sources are always scanned."""
    area = source["area"]
    return area if isinstance(area, list) else [area]
