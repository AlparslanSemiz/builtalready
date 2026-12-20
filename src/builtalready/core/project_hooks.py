"""Putting the plugin's hooks into a project's `.claude/settings.json` (`builtalready init`): which
entries of ours a project lacks or holds in an older text. Everything else stays as it is."""

import copy
from typing import Any


class SettingsError(ValueError):
    """The settings have a shape that Claude Code would not read either; nothing is changed."""


def _kind(command: str) -> str:
    """What one of our commands does, in this and every earlier version: an older text is
    recognised by it and replaced by the packaged one. "" for a command that is not ours."""
    if command.startswith("builtalready remind"):
        return "remind"
    if command.startswith("echo ") and "builtalready skill" in command:
        return "session reminder"
    return ""


def _groups(hooks: dict[str, Any], event: str) -> list[dict[str, Any]]:
    """The matcher groups of one event, after a check of their shape; created if missing."""
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise SettingsError(f"`hooks.{event}` is not a list")
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks", []), list):
            raise SettingsError(f"`hooks.{event}` holds an entry without a list of hooks")
    return groups


def _find(groups: list[dict[str, Any]], command: str) -> tuple[list[Any], int] | None:
    """The list and place of the hook in `groups` that is `command` or an older text of it: the
    same text first, then the same kind."""
    handlers = [
        (group["hooks"], index)
        for group in groups
        for index, handler in enumerate(group.get("hooks", []))
        if isinstance(handler, dict) and isinstance(handler.get("command"), str)
    ]
    same = [place for place in handlers if place[0][place[1]]["command"] == command]
    kind = _kind(command)
    older = [place for place in handlers if kind and _kind(place[0][place[1]]["command"]) == kind]
    return (same or older or [None])[0]


def _merge_group(groups: list[dict[str, Any]], event: str, group: dict[str, Any]) -> list[str]:
    """Put the hooks of one group of ours into `groups` (changed in place); what changed."""
    changes, missing = [], []
    for handler in group["hooks"]:
        place = _find(groups, handler["command"])
        if place is None:
            missing.append(copy.deepcopy(handler))
        elif place[0][place[1]]["command"] != handler["command"]:
            place[0][place[1]] = copy.deepcopy(handler)
            changes.append(f"updated the {event} hook")
    if missing:
        groups.append({**copy.deepcopy(group), "hooks": missing})
        changes.extend(f"added the {event} hook" for _ in missing)
    return changes


def merge(settings: object, ours: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """`settings` with the hooks of `ours` (the `hooks` object of `hooks/hooks.json`), and what
    changed. A hook of ours that is there with the same command text is left as it is (also its
    timeout); one with an older text of ours is replaced in its place; a missing one is added at
    the end of its event, in a group of its own. Raise `SettingsError` for a shape that cannot
    hold hooks."""
    if not isinstance(settings, dict):
        raise SettingsError("the file does not hold a JSON object")
    result = copy.deepcopy(settings)
    hooks = result.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SettingsError("`hooks` is not an object")
    changes = []
    for event, our_groups in ours.items():
        groups = _groups(hooks, event)
        for group in our_groups:
            changes += _merge_group(groups, event, group)
    return result, changes
