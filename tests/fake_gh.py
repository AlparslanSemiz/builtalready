"""A fake `gh` that answers the batched reads of `sources.github`."""

import json
import re
import subprocess

from builtalready.infra import net
from builtalready.sources.github import github_batch


def node(name: str, **extra: object) -> dict:
    return {
        "nameWithOwner": name,
        "url": f"https://github.com/{name}",
        "description": "md link checker",
        "stargazerCount": 722,
        "pushedAt": "2026-10-22T09:25:26Z",
        "isArchived": False,
        "owner": {"__typename": "User"},
        "licenseInfo": {"spdxId": "ISC"},
        "primaryLanguage": {"name": "JavaScript"},
        "repositoryTopics": {"nodes": [{"topic": {"name": "markdown"}}, {"topic": {"name": "a"}}]},
        "issues": {"totalCount": 16},
        "pullRequests": {"totalCount": 3},
    } | extra


PART = re.compile(r"\.\.\.\s*on\s+\w+|\.\.\.\w+|\w+\s*:\s*\w+|\w+|[{}]")


def _selection(query: str) -> dict:
    """What a query asks for, as nested dicts: field (or its alias) to the fields inside it."""
    tree: dict = {}
    open_, inside = [tree], tree
    for part in PART.findall(re.sub(r"\([^()]*\)", "", re.sub(r'"[^"]*"', "", query))):
        if part == "{":
            open_.append(inside)
        elif part == "}":
            open_.pop()
        elif re.match(r"\.\.\.\s*on\s", part):  # `... on Blob`: its fields join the outer ones
            inside = open_[-1]
        else:
            inside = open_[-1].setdefault(part.split(":")[0].strip(), {})
    return tree


def _asked(value: object, fields: dict) -> object:
    """The answer with only the fields that the query names, as GitHub gives it."""
    if isinstance(value, list):
        return [_asked(entry, fields) for entry in value]
    if not isinstance(value, dict):
        return value
    return {key: _asked(entry, fields[key]) for key, entry in value.items() if key in fields}


def fake_gh(
    monkeypatch, nodes: dict[str, dict | None], call: list, errors: dict[str, tuple] | None = None
) -> None:
    """GraphQL: `nodes` answer the aliases of the query; None is a null node (gh exits non-zero).
    `errors`: name → (type, *path inside the alias) of an error entry, e.g. ("NOT_FOUND",)."""
    monkeypatch.setattr(net, "is_installed", lambda: True)
    errors = errors or {}

    def gh(*arg, **_k):
        query = arg[-1]
        call.append(query)
        names = [a for a in nodes if f'"{a.split("/")[1]}"' in query]
        tree = _selection(query)
        data = {}
        for i, a in enumerate(names):
            fields = tree["query"][f"r{i}"]
            whole = tree["Repository"] if "...d" in fields else fields  # `fragment d`
            data[f"r{i}"] = _asked(nodes[a], whole)
        entries = [
            {"type": errors[a][0], "path": [f"r{i}", *errors[a][1:]]}
            for i, a in enumerate(names)
            if a in errors
        ]
        output = json.dumps({"data": data} | ({"errors": entries} if entries else {}))
        if None in data.values():
            raise subprocess.CalledProcessError(1, ["gh"], output=output, stderr="NOT_FOUND")
        return output

    monkeypatch.setattr(github_batch.github_cli, "gh", gh)


def files_node(**entries):
    """The node of a repository with these files: a text, (text, mode) or None."""
    pairs = {k: v if isinstance(v, tuple) else (v, 0o100644) for k, v in entries.items() if v}
    files = {k: {"mode": mode, "object": {"text": text}} for k, (text, mode) in pairs.items()}
    return {"head": dict.fromkeys(entries) | files}
