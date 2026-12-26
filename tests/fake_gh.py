"""A fake `gh` that answers the batched reads of `sources.github`."""

import json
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
        data = {f"r{i}": nodes[a] for i, a in enumerate(names)}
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
