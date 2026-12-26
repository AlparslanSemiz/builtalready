"""`builtalready init [DIR]`: put the skill and the plugin's hooks into one project.

Claude Code then uses the tool there without a plugin in an agent profile (docs/measurements.md: 8 of
9 small tasks searched with these two files, 9 of 9 with the plugin, 2 to 3 with a line in
`CLAUDE.md`). The files come from the installed package, which carries the plugin's own files.

- It writes `.claude/skills/builtalready/SKILL.md` and adds our hooks to `.claude/settings.json`.
- A hook is ours only when its command is exactly a text we ship or shipped; an older one is
  replaced by the packaged one. Every other key and hook stays as it is. A second run changes
  nothing.
- Before it writes anything, it refuses an agent profile (the home folder's `.claude` or
  `CLAUDE_CONFIG_DIR`), a link that leads out of the project folder, and settings that are not
  valid JSON.
- A file that could not be written means a non-zero exit."""

import argparse
import importlib.metadata
import json
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from builtalready.core.agent import project_hooks
from builtalready.infra import errors
from builtalready.infra.files import DATA, read_regular, write_atomic

CLAUDE = Path(".claude")
SKILL = CLAUDE / "skills/builtalready/SKILL.md"
SETTINGS = CLAUDE / "settings.json"
READ_MAX = 1024 * 1024  # bytes; the skill and a settings file are a few KB
# In a wheel the build puts the plugin's files under data/plugin/; in the source tree they are
# only at their places in the plugin layout of the repository (one copy in git).
SOURCES = {
    "SKILL.md": Path("skills/builtalready/SKILL.md"),
    "hooks.json": Path("hooks/hooks.json"),
}
REPOSITORY = Path(__file__).resolve().parents[3]


class Change(NamedTuple):
    """One file of the project: where, the new bytes (None: unchanged), and what is said."""

    path: Path
    payload: bytes | None
    note: str


def packaged(name: str) -> bytes:
    """The bytes of one of the plugin's files as this installation carries them."""
    built = DATA / "plugin" / name
    try:
        return (built if built.is_file() else REPOSITORY / SOURCES[name]).read_bytes()
    except OSError:
        errors.stop(f"this installation lacks {built}; reinstall builtalready")


def _existing(path: Path) -> bytes | None:
    try:
        return read_regular(path, READ_MAX)
    except FileNotFoundError:
        return None
    except OSError as error:  # a folder in its place, no permission, too large: before any write
        errors.stop(f"{path} cannot be read ({error.strerror or error})")


def _same_text(left: bytes, right: bytes) -> bool:
    """Equal apart from line ends (a checkout on Windows may have either)."""
    return left.replace(b"\r\n", b"\n") == right.replace(b"\r\n", b"\n")


def _skill(folder: Path, version: str) -> Change:
    path, new = folder / SKILL, packaged("SKILL.md")
    old = _existing(path)
    if old is None:
        return Change(path, new, "created")
    if _same_text(old, new):
        return Change(path, None, "unchanged")
    return Change(path, new, f"updated to the text of builtalready {version}")


def _settings(folder: Path) -> Change:
    """The merged settings; stop if the file cannot be read as settings (nothing is written)."""
    path = folder / SETTINGS
    old = _existing(path)
    try:
        current = {} if old is None else json.loads(old)
        ours = json.loads(packaged("hooks.json"))["hooks"]
        merged, changes = project_hooks.merge(current, ours)
        payload = (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode()
    except (json.JSONDecodeError, RecursionError) as error:
        errors.stop(f"{path} is not valid JSON ({error}); nothing changed")
    except (UnicodeError, project_hooks.SettingsError) as error:
        errors.stop(f"{path}: {error}; nothing changed")
    if old is None:
        return Change(path, payload, "created")
    return Change(path, payload, ", ".join(changes)) if changes else Change(path, None, "unchanged")


def _same(left: Path, right: Path) -> bool:
    """Whether two paths name the same folder: by identity when both exist (a file system that
    ignores case sees `/Users/Name` and `/Users/name` as one), else by their resolved text."""
    try:
        if left.exists() and right.exists():
            return left.samefile(right)
        return left.resolve() == right.resolve()
    except OSError:
        return False


def _is_profile(folder: Path) -> bool:
    """Whether the project's `.claude` is an agent profile of Claude Code: the home folder's
    `.claude`, or the folder that `CLAUDE_CONFIG_DIR` names. A subfolder of home is a project."""
    target = folder / CLAUDE
    if _same(folder, Path.home()):
        return True
    named = os.environ.get("CLAUDE_CONFIG_DIR")
    if not named:
        return False
    profile = Path(named).expanduser()
    if target.exists() and profile.exists():
        return _same(target, profile)
    return _same(folder, profile.parent) and profile.name.casefold() == CLAUDE.name.casefold()


def _link_out(folder: Path, root: Path, step: Path) -> bool:
    """Whether `step` is a link (or a Windows junction) that leads out of the project folder."""
    path = folder / step
    return (path.is_symlink() or path.is_junction()) and not path.resolve().is_relative_to(root)


def _refuse_outside(folder: Path) -> None:
    """Stop before any write when `.claude` is an agent profile, or when a link on the way to a
    file of ours leads out of the project folder (a link that stays inside is fine). The way is
    checked from the project folder down; a step that cannot be checked is refused too."""
    if _is_profile(folder):
        errors.stop(
            f"{folder / CLAUDE} is an agent profile, not a project; for a profile, install the "
            "plugin (README: With coding agents); nothing changed"
        )
    root = folder.resolve()
    for relative in (SKILL, SETTINGS):
        for step in (*reversed(relative.parents[:-1]), relative):
            try:
                out = _link_out(folder, root, step)
            except (OSError, RuntimeError) as error:  # unreadable folder, a loop of links
                errors.stop(f"{folder / step} cannot be checked ({error}); nothing changed")
            if out:
                errors.stop(f"{folder / step} is a link out of the project folder; nothing changed")


def _write(folder: Path, change: Change) -> bool:
    """Write one file and print its line; False (and a line on standard error) if it failed."""
    shown = change.path.relative_to(folder)
    if change.payload is not None:
        try:
            write_atomic(change.path, change.payload)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            print(f"{shown}: not written ({reason})", file=sys.stderr)
            return False
    print(f"{shown}: {change.note}")
    return True


def main(argv: Sequence[str]) -> None:
    """Check the folder and plan both files first (a refusal stops before anything is written),
    then write them. Exit code 1 when a file could not be written; the other is still written."""
    parser = argparse.ArgumentParser(
        prog="builtalready init",
        description="Put the builtalready skill and the session hooks into one project for "
        "Claude Code (.claude/skills/ and .claude/settings.json), without a plugin. Hooks that "
        "are not exactly ours stay. Refuses an agent profile (~/.claude). Run it again after "
        "an update: it changes only what is missing or older. Exit 1: a file was not written.",
    )
    parser.add_argument("dir", nargs="?", default=".", help="the project folder (default: here)")
    folder = Path(parser.parse_args(argv).dir)
    if not folder.is_dir():
        errors.stop(f"{folder} is not a folder")
    _refuse_outside(folder)
    changes = [_skill(folder, importlib.metadata.version("builtalready")), _settings(folder)]
    done = [_write(folder, change) for change in changes]  # every file is tried
    if shutil.which("builtalready") is None:
        print("note: `builtalready` is not on PATH; the Stop hook calls it", file=sys.stderr)
    if not all(done):
        raise SystemExit(1)
