"""The registry: what your project already knows about tools.

`BUILTALREADY_REGISTRY` (else the key `registry` of a configuration file) names a TOML file with
the tools you use, try or have rejected (`[[tools]]`), the parts you built yourself
(`[[in_house]]`) and extra lists to scan (`[[sources]]`); see docs/registry.md. Without it there
are only the sources that ship with the package."""

import os
import tomllib
from pathlib import Path
from typing import Any

from builtalready.core.github_urls import repo_name
from builtalready.infra import config, errors, json_schema
from builtalready.infra.files import parse_toml, read_regular, read_toml

VARIABLE, BUNDLED = "BUILTALREADY_REGISTRY", "sources.toml"
LIMIT = 4 * 2**20  # bytes of your registry file
Registry = dict[str, list[dict[str, Any]]]  # "sources", "tools", "in_house"


def load() -> Registry:
    """The bundled sources plus your own file, if there is one."""
    data: Registry = {"sources": read_toml(BUNDLED)["sources"], "tools": [], "in_house": []}
    if path := own_path():
        own = _read_own(path)
        data = {part: [*entries, *own.get(part, [])] for part, entries in data.items()}
    return data


def own_path() -> Path | None:
    """Your registry: `BUILTALREADY_REGISTRY`, else the key `registry` of the configuration
    files (`infra.config`), else none."""
    if path := os.environ.get(VARIABLE):
        return Path(path)
    loaded = config.load()
    return Path(loaded.values["registry"]) if loaded and "registry" in loaded.values else None


def _read_own(path: Path) -> Registry:
    """Your registry file; a file that cannot be read or breaks the schema ends the run. Only a
    regular file of at most `LIMIT` bytes is read (a configuration file can name it)."""
    try:
        data = parse_toml(read_regular(path, LIMIT))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        errors.stop(f"cannot read the registry {path}: {error}")
    if problems := json_schema.validator("registry")(data):
        errors.stop(f"the registry {path} is malformed: {'; '.join(problems[:3])}")
    return data


def key(url: str) -> str:
    """Matching key of an address: `owner/name` in lower case for a GitHub repository, else the
    address itself."""
    repo = repo_name(url)
    return repo.lower() if repo else url.lower().rstrip("/")


def record_state(data: Registry) -> dict[str, str]:
    """{matching key: status}, for a rejected tool with the reason ("rejected: needs Java")."""
    return {
        key(tool["url"]): f"rejected: {tool['note']}"
        if tool["status"] == "rejected"
        else tool["status"]
        for tool in data["tools"]
    }


def areas(source: dict[str, Any]) -> list[str]:
    """The areas of a source: one name or a list; `general` sources are always scanned."""
    area = source["area"]
    return area if isinstance(area, list) else [area]
