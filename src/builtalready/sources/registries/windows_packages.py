"""Is a winget or Scoop package that a README names the project's own (network)? Both lists are
public repositories in which every change is reviewed; the record says where the installer comes
from."""

import functools
import json

from builtalready.core.candidate import Candidate
from builtalready.core.install import windows
from builtalready.core.view import brief
from builtalready.infra import concurrency, errors
from builtalready.sources import remote_search

WINGET = "repos/microsoft/winget-pkgs/contents/manifests"
SCOOP = "repos/ScoopInstaller/Main/contents/bucket"
ROWS = 5  # each costs up to three reads


def add(candidates: list[Candidate]) -> None:
    """Write `windows_command` to the first rows that Windows has no other command for. What cannot
    be read is not proven, so it is not shown."""
    if not brief.ON_WINDOWS:
        return
    rows = [row for row in candidates if row.get("windows_said") and _needs_one(row)][:ROWS]
    jobs = [functools.partial(_proven, row.get("windows_said") or [], row["name"]) for row in rows]
    for row, answer in zip(rows, concurrency.run_concurrently(jobs), strict=True):
        if command := answer.result():
            row["windows_command"] = command


def _needs_one(row: Candidate) -> bool:
    packages = [package for package in row.get("packages") or [] if "outdated" not in package]
    return bool(packages) and packages[0]["manager"].startswith("brew")


def _proven(commands: list[str], repo: str) -> str:
    """The first command whose record belongs to the repository, else empty."""
    for command in commands[:3]:
        named = windows.NAME.search(command)
        is_ours = _is_in_winget if command.startswith("winget") else _is_in_scoop
        try:
            if named and is_ours(named[1], repo):
                return command
        except errors.ERRORS:
            continue
    return ""


def _is_in_winget(name: str, repo: str) -> bool:
    if "." not in name:
        return False  # a search word, not an id: winget may find another package
    folder = f"{WINGET}/{name[0].lower()}/{name.replace('.', '/')}"
    entries = json.loads(remote_search.read_github(folder))
    version = windows.newest([str(entry["name"]) for entry in entries])
    path = f"{folder}/{version}/{name}.installer.yaml"
    return bool(version) and windows.winget_is_of(remote_search.read_github(path, raw=True), repo)


def _is_in_scoop(name: str, repo: str) -> bool:
    manifest = remote_search.read_github(f"{SCOOP}/{name.lower()}.json", raw=True)
    return windows.scoop_is_of(manifest, repo)
