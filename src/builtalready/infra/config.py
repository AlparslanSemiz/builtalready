"""Reading the configuration files (docs/configuration.md): the user file, the project file
(`paths.project_config`) or the one file that `BUILTALREADY_CONFIG` names (`/dev/null`: none).
What the keys mean is in `core.need.defaults`.

A project file can come with a cloned repository, so it is data from outside: it may set only the
closed keys of the schema (`schemas/config.json`, `defaults.problems`); anything else ends the run
(exit 2) with the key named. A link is refused, a file of another user or in a directory of
another user is not read, its registry must lie inside the folder of the file, and a line on
standard error says when one is in effect. Nothing in here may end in a traceback."""

import contextlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple, NoReturn

from builtalready.core.need import defaults, private_words, spec_rules
from builtalready.core.output_types import Scope
from builtalready.core.safe_text import sanitize
from builtalready.infra import errors, json_schema, outgoing, paths
from builtalready.infra.files import parse_toml, read_regular

LIMIT = 64 * 1024  # bytes of one file
READ_ERRORS = (OSError, ValueError, RecursionError)  # invalid UTF-8 and TOML are ValueErrors
_STATE = {"ignored": False}  # `ignored` sets it for its block (exams and the golden run)
_NOTED: set[Path] = set()  # project files that `_note` already named on standard error


class Loaded(NamedTuple):
    """The defaults in effect: the files read (scope, path), the merged keys, key → scope."""

    files: list[tuple[Scope, Path]]
    values: dict[str, Any]
    origin: dict[str, Scope]


@contextlib.contextmanager
def ignored() -> Iterator[None]:
    """Inside the block no configuration file is read (exams and the golden run)."""
    _STATE["ignored"] = True
    try:
        yield
    finally:
        _STATE["ignored"] = False


def locate() -> list[tuple[Scope, Path]]:
    """The files that take part, user file first. The variable replaces both. A project file of
    another user, or in another user's directory, is left out with a note."""
    if (named := os.environ.get(paths.CONFIG_VARIABLE)) is not None:
        return [] if not named or paths.is_off(named) else [("variable", Path(named))]
    user = paths.user_config()
    found: list[tuple[Scope, Path]] = [("user", user)] if os.path.lexists(user) else []
    try:
        project = paths.project_config(Path.cwd())
    except OSError:  # the working directory was deleted: no project
        project = None
    if project is not None and _foreign(project):
        _note(project, "belongs to another user (or lies in a directory of one); it is not read")
        project = None
    if project is not None:
        found.append(("project", project))
    return found


def private_list() -> list[str]:
    """The `private` words of the user's file and of the one that the variable names. The user's
    count always: `BUILTALREADY_CONFIG=/dev/null` turns defaults off, not a protection."""
    named = [(scope, path) for scope, path in locate() if scope != "project"]
    user = paths.user_config()
    if os.path.lexists(user) and all(path != user for _, path in named):
        named.append(("user", user))
    words = [word for scope, path in named for word in _read(scope, path).get("private", [])]
    return list(dict.fromkeys(map(str, words)))


def load() -> Loaded | None:
    """The merged defaults, or None if no file takes part (or inside `ignored`)."""
    outgoing.guard(private_list())
    if _STATE["ignored"] or not (files := locate()):
        return None
    values, origin = defaults.merge([(scope, _read(scope, path)) for scope, path in files])
    spec = spec_rules.from_input(defaults.spec_input(values))
    if problems := json_schema.validator("spec")(spec):
        _stop(files[-1][1], f"its conditions do not fit a spec: {'; '.join(problems[:3])}")
    for scope, path in files:
        if scope == "project":
            named = origin.get("registry") == "project"
            registry_note = " (its registry is read without its [[sources]])" if named else ""
            _note(
                path,
                f"sets the defaults of this search{registry_note}; "
                f"{paths.CONFIG_VARIABLE}=/dev/null turns them off (your `private` words stay)",
            )
    return Loaded(files, values, origin)


def _read(scope: str, path: Path) -> dict[str, Any]:
    """One file: read as TOML, checked against the schema and the rules, the registry path
    resolved. Every way it can fail ends the run with exit code 2 and the file named."""
    try:
        if scope == "project" and path.is_symlink():
            _stop(path, "a link is not read as a project file")
        # No link at the last component is followed; a parent directory that is replaced
        # between the check above and the open is not covered.
        data = parse_toml(read_regular(path, LIMIT, follow=scope != "project"))
        if problems := json_schema.validator("config")(data) or defaults.problems(scope, data):
            _stop(path, "; ".join(problems[:3]))
        if "registry" in data:
            data["registry"] = str(_registry(scope, path, data["registry"]))
    except READ_ERRORS as error:
        _stop(path, f"cannot read it ({type(error).__name__}: {error})")
    return data


def _registry(scope: str, path: Path, value: str) -> Path:
    """The registry path, relative to the folder of the file; that of a project file must lie
    inside that folder after every link is followed."""
    base = path.parent.resolve()
    try:
        target = (base / (value if scope == "project" else Path(value).expanduser())).resolve()
    except RuntimeError as error:  # "~someone" without such a user
        _stop(path, f"registry: cannot find the path ({error})")
    if scope != "project":
        return target
    if not target.is_relative_to(base):
        _stop(path, "registry: a project file can only name a file inside its own folder")
    return base / value  # its last part is opened without following a link (`sources.own_registry`)


def _foreign(path: Path) -> bool:
    """Is the file, or the directory it lies in, owned by another user? Windows has no owner ids
    here: there the check is left out."""
    if not hasattr(os, "getuid"):
        return False
    try:
        owners = {path.lstat().st_uid, path.parent.stat().st_uid}
    except OSError:
        return True
    return owners != {os.getuid()}


def _note(path: Path, message: str) -> None:
    """One line on standard error per project file and run."""
    if path not in _NOTED:
        _NOTED.add(path)
        print(f"builtalready: the project file {sanitize(path)} {message}", file=sys.stderr)


def _stop(path: Path, message: str) -> NoReturn:
    errors.stop(f"configuration file {sanitize(path)}: {sanitize(message)[:400]}")


def refuse_private(texts: list[str]) -> None:
    """End the run before anything is sent if a text has a word that the user's file marks as
    private: no wording of an exclusion has to be understood for that."""
    load()
    if word := private_words.first(private_list(), texts):
        errors.stop(
            "nothing was sent: the need or a condition (of the call or your configuration file) "
            f"contains {sanitize(word)!r}, which your configuration marks as private"
        )
