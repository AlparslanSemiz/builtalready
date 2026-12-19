"""Small files of repositories (manifests, documentation, compose files) by the batched GraphQL
read of `github_batch` (if it is on). Not kept on disk: every run asks again."""

import json
from collections.abc import Sequence

from builtalready.core import parsing
from builtalready.infra import disk_cache, net
from builtalready.sources import github_batch


def read_files(names: Sequence[str], files: Sequence[str]) -> dict[str, dict[str, str]]:
    """Repo name → {file: text} of small files, by GraphQL requests (if on, like `prefetch`); a file
    that does not exist is absent. There is no REST path behind it, so a failed request is sent once
    more."""
    nodes = read_nodes(names, blobs(files))
    return {name: texts(node, files) for name, node in nodes.items()}


def blobs(files: Sequence[str]) -> str:
    """The GraphQL fields that read `files` (alias `f<i>`) from the default branch."""
    return " ".join(
        f"f{i}: object(expression: {json.dumps(f'HEAD:{file}')}) {{ ... on Blob {{ text }} }}"
        for i, file in enumerate(files)
    )


def texts(node: dict, files: Sequence[str]) -> dict[str, str]:
    """{file: text} of the files a node of `blobs(files)` holds."""
    found = {file: (node.get(f"f{j}") or {}).get("text") for j, file in enumerate(files)}
    return {file: text for file, text in found.items() if isinstance(text, str)}


def read_nodes(names: Sequence[str], body: str) -> dict[str, dict]:
    """Repo name → its GraphQL node with the fields of `body` ({} if the repo gave none), by
    requests of `BATCH` repos (if on, like `prefetch`; else nothing). A failed request is sent
    once more; one that fails again loses only its batch."""
    off = github_batch.PERSISTENT["dir"] is None or disk_cache.STATE["dir"] is not None
    if off or not net.is_installed():
        return {}
    names = [name for name in names if parsing.is_repo(name)]  # a web candidate may have no repo
    found = {}

    def read(chunk: Sequence[str]) -> None:
        text_query = github_batch.query(chunk, body)
        data = github_batch.graphql(text_query) or github_batch.graphql(text_query)
        for i, name in enumerate(chunk):
            node = data.get(f"r{i}")
            found[name] = node if isinstance(node, dict) else {}

    github_batch.in_batches(names, read)
    return found
