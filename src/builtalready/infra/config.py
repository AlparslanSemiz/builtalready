"""Reading the configuration files (docs/configuration.md): the user file, the project file
(`paths.project_config`, from the working directory upwards) or the one file that
`BUILTALREADY_CONFIG` names (`/dev/null`: none). What the keys mean is in `core.defaults`.

A project file can come with a cloned repository, so it is data from outside: it may set only the
keys of the schema (`schemas/config.json`); a wrong key or type ends the run (exit 2) with the key
named, its registry must lie inside the project, a file of another user is not read, and a line on
standard error says when one is in effect."""

import contextlib
import os
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple, NoReturn

from builtalready.core import defaults, spec_rules
from builtalready.core.parsing import sanitize
from builtalready.infra import errors, json_schema, paths
from builtalready.infra.files import parse_toml, read_regular

LIMIT = 64 * 1024  # bytes of one file
_STATE = {"ignored": False}  # measurements (exams, the golden run) read no file
_NOTED: set[Path] = set()  # project files already named on standard error


class Loaded(NamedTuple):
    """The defaults in effect: the files read (scope, path), the merged keys, key → scope."""

    files: list[tuple[str, Path]]
    values: dict[str, Any]
    origin: dict[str, str]


@contextlib.contextmanager
def ignored() -> Iterator[None]:
    """Inside the block no configuration file is read (exams and the golden run)."""
    _STATE["ignored"] = True
    try:
        yield
    finally:
        _STATE["ignored"] = False


def locate() -> list[tuple[str, Path]]:
    """The files that take part, user file first; only existing ones. The variable replaces
    both."""
    if (named := os.environ.get(paths.CONFIG_VARIABLE)) is not None:
        return [] if named in ("", os.devnull) else [("variable", Path(named))]
    project = paths.project_config(Path.cwd())
    user = paths.user_config()
    found = [("user", user)] if user.is_file() else []
    return found + ([("project", project)] if project is not None else [])


def load() -> Loaded | None:
    """The merged defaults, or None if no file takes part (or inside `ignored`)."""
    if _STATE["ignored"] or not (files := locate()):
        return None
    values, origin = defaults.merge([(scope, _read(scope, path)) for scope, path in files])
    spec = spec_rules.from_input(defaults.spec_input(values))
    if problems := json_schema.validator("spec")(spec):
        _stop(files[-1][1], f"its conditions do not fit a spec: {'; '.join(problems[:3])}")
    for scope, path in files:
        if scope == "project" and path not in _NOTED:
            _NOTED.add(path)
            print(
                f"builtalready: defaults from the project file {sanitize(path)} are in effect "
                f"({paths.CONFIG_VARIABLE}=/dev/null turns them off)",
                file=sys.stderr,
            )
    return Loaded(files, values, origin)


def _read(scope: str, path: Path) -> dict[str, Any]:
    """One file: read as TOML, checked against the schema, the registry path resolved."""
    try:
        if scope == "project" and path.stat().st_uid != os.getuid():
            _stop(path, "it belongs to another user; it is not read")
        data = parse_toml(read_regular(path, LIMIT))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        _stop(path, f"cannot read it ({sanitize(error)})")
    if problems := json_schema.validator("config")(data):
        _stop(path, "; ".join(problems[:3]))
    if unknown := defaults.unknown_licenses(data):
        _stop(path, f"not a license family that can be checked: {', '.join(unknown)}")
    if "registry" in data:
        data["registry"] = str(_registry(scope, path, data["registry"]))
    return data


def _registry(scope: str, path: Path, value: str) -> Path:
    """The registry path: relative to the file; the one of a project file inside the project."""
    base = path.resolve().parent
    target = (base / Path(value).expanduser() if scope != "project" else base / value).resolve()
    if scope == "project" and not target.is_relative_to(base):
        _stop(path, "registry: a project file can only name a file inside the project")
    return target


def _stop(path: Path, message: str) -> NoReturn:
    errors.stop(f"configuration file {sanitize(path)}: {sanitize(message)[:400]}")
