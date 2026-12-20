"""Putting the plugin's hooks into a project's `.claude/settings.json` (`builtalready init`): which
entries of ours a project lacks or holds in an older text. A hook is ours only when its command
is exactly a text we ship or shipped; every other hook is the user's and stays as it is."""

import copy
from typing import Any

# Command texts of our hooks that earlier releases shipped in `hooks/hooks.json` and the current
# one no longer does, by event (from `git log -p -- hooks/hooks.json`; none so far). A release
# that changes a command adds the outgoing text here, so `init` replaces it in projects.
EARLIER: dict[str, tuple[str, ...]] = {}

Place = tuple[list[Any], int]  # a list of hooks and the index of one hook in it


class SettingsError(ValueError):
    """The settings have a shape that Claude Code would not read either; nothing is changed."""


def _groups(hooks: dict[str, Any], event: str) -> list[dict[str, Any]]:
    """The matcher groups of one event, after a check of their shape; created if missing."""
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise SettingsError(f"`hooks.{event}` is not a list")
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks", []), list):
            raise SettingsError(f"`hooks.{event}` holds an entry without a list of hooks")
    return groups


def _places(groups: list[dict[str, Any]], texts: set[str]) -> list[Place]:
    """Where in `groups` a hook stands whose command is exactly one of `texts`, in file order."""
    return [
        (group["hooks"], index)
        for group in groups
        for index, handler in enumerate(group.get("hooks", []))
        if isinstance(handler, dict) and handler.get("command") in texts
    ]


def _merge_handler(groups: list[dict[str, Any]], event: str, handler: dict[str, Any]) -> list[str]:
    """Make our `handler` stand once in `groups` (changed in place); what changed. Kept: the first
    hook with its exact text (also its timeout); else the first earlier text, replaced by ours.
    Further copies go, and so does a group that only they filled. Nothing there: it is added."""
    command = handler["command"]
    places = _places(groups, {command, *EARLIER.get(event, ())})
    if not places:
        groups.append({"hooks": [copy.deepcopy(handler)]})
        return [f"added the {event} hook"]
    current = [place for place in places if place[0][place[1]]["command"] == command]
    keep = (current or places)[0]
    changes = []
    if not current:
        keep[0][keep[1]] = copy.deepcopy(handler)
        changes.append(f"updated the {event} hook")
    copies = [place for place in places if place[0] is not keep[0] or place[1] != keep[1]]
    for hooks, index in reversed(copies):
        del hooks[index]
        changes.append(f"removed a second {event} hook of ours")
    emptied = {id(hooks) for hooks, _ in copies}  # a group that only copies filled goes
    groups[:] = [
        group for group in groups if id(group.get("hooks")) not in emptied or group["hooks"]
    ]
    return changes


def merge(settings: object, ours: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """`settings` with the hooks of `ours` (the `hooks` object of `hooks/hooks.json`), and what
    changed. A missing hook of ours is added at the end of its event, in a group of its own.
    Raise `SettingsError` for a shape that cannot hold hooks."""
    if not isinstance(settings, dict):
        raise SettingsError("the file does not hold a JSON object")
    result = copy.deepcopy(settings)
    hooks = result.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SettingsError("`hooks` is not an object")
    changes = []
    for event, our_groups in ours.items():
        groups = _groups(hooks, event)
        for handler in (handler for group in our_groups for handler in group["hooks"]):
            changes += _merge_handler(groups, event, handler)
    return result, changes
