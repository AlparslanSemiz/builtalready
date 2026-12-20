"""`builtalready init [DIR]`: put the skill and the plugin's hooks into one project, so that Claude
Code uses the tool there without a plugin in an agent profile (docs/evaluation.md: 8 of 9 small
tasks searched with these two files, 9 of 9 with the plugin, 2 to 3 with a line in `CLAUDE.md`).

It writes `.claude/skills/builtalready/SKILL.md` and adds our hooks to `.claude/settings.json`,
leaving every other key and hook as it is. A second run changes nothing; an older text of ours
is replaced by the packaged one. Settings that are not valid JSON stop it before anything is
written. The files come from the installed package, which carries the plugin's own files."""

import argparse
import importlib.metadata
import json
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from builtalready.core import project_hooks
from builtalready.infra import errors
from builtalready.infra.files import DATA, write_atomic

SKILL = Path(".claude/skills/builtalready/SKILL.md")
SETTINGS = Path(".claude/settings.json")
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
    return (built if built.is_file() else REPOSITORY / SOURCES[name]).read_bytes()


def _existing(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:  # a folder in its place, no permission: stop before any write
        errors.stop(f"{path} cannot be read ({error.strerror or type(error).__name__})")


def _skill(folder: Path, version: str) -> Change:
    path, new = folder / SKILL, packaged("SKILL.md")
    old = _existing(path)
    if old is None:
        return Change(path, new, "created")
    if old.replace(b"\r\n", b"\n") == new:  # a checkout with Windows line ends is the same text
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
    except json.JSONDecodeError as error:
        errors.stop(f"{path} is not valid JSON ({error.msg}, line {error.lineno}); nothing changed")
    except (UnicodeDecodeError, project_hooks.SettingsError) as error:
        errors.stop(f"{path}: {error}; nothing changed")
    payload = (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode()
    if old is None:
        return Change(path, payload, "created")
    return Change(path, payload, ", ".join(changes)) if changes else Change(path, None, "unchanged")


def _write(folder: Path, change: Change) -> bool:
    """Write one file and print its line; False if it could not be written."""
    shown = change.path.relative_to(folder)
    if change.payload is not None:
        try:
            write_atomic(change.path, change.payload)
        except OSError as error:
            print(f"{shown}: not written ({error.strerror or type(error).__name__})")
            return False
    print(f"{shown}: {change.note}")
    return True


def main(argv: Sequence[str]) -> None:
    """Plan both files first (a broken settings file stops before anything is written), then
    write them. Exit code 1 only when no file could be written."""
    parser = argparse.ArgumentParser(
        prog="builtalready init",
        description="Put the builtalready skill and the session hooks into one project for "
        "Claude Code (.claude/skills/ and .claude/settings.json), without a plugin. "
        "Run it again after an update: it changes only what is missing or older.",
    )
    parser.add_argument("dir", nargs="?", default=".", help="the project folder (default: here)")
    folder = Path(parser.parse_args(argv).dir)
    if not folder.is_dir():
        errors.stop(f"{folder} is not a folder")
    changes = [_skill(folder, importlib.metadata.version("builtalready")), _settings(folder)]
    done = [_write(folder, change) for change in changes]  # every file is tried
    if not any(done):
        raise SystemExit(1)
    if shutil.which("builtalready") is None:
        print("note: `builtalready` is not on PATH; the Stop hook calls it", file=sys.stderr)
