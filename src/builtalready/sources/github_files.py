"""Small files of repositories (manifests, documentation, compose files) by the batched GraphQL
read of `github_batch` (if it is on). Not kept on disk: every run asks again."""

import json
from collections.abc import Container, Sequence

from builtalready.core import parsing, repo_gate
from builtalready.infra import disk_cache, net
from builtalready.sources import github_batch


def read_files(names: Sequence[str], files: Sequence[str]) -> dict[str, dict[str, str]]:
    """Repo name → {file: text} of small files, by GraphQL requests (if on, like `prefetch`); a file
    that does not exist is absent, a repo that could not be read too (`unread`). There is no REST
    path behind it, so a failed request is sent once more."""
    nodes = read_nodes(names, blobs(files))
    return {name: texts(node, files) for name, node in nodes.items()}


def blobs(files: Sequence[str]) -> str:
    """The GraphQL fields that read `files` (alias `f<i>`) from the default branch."""
    return " ".join(
        f"f{i}: object(expression: {json.dumps(f'HEAD:{file}')}) {{ ... on Blob {{ text }} }}"
        for i, file in enumerate(files)
    )


def texts(node: dict, files: Sequence[str]) -> dict[str, str]:
    """{file: text} of the files a node of `blobs(files)` holds, without symbolic links (their
    text is only a path)."""
    found = {file: (node.get(f"f{j}") or {}).get("text") for j, file in enumerate(files)}
    return {
        file: text
        for file, text in found.items()
        if isinstance(text, str) and not github_batch.is_link(text)
    }


def _is_off() -> bool:
    off = github_batch.PERSISTENT["dir"] is None or disk_cache.STATE["dir"] is not None
    return off or not net.is_installed()


def read_nodes(names: Sequence[str], body: str) -> dict[str, dict]:
    """Repo name → its GraphQL node with the fields of `body` ({} if GitHub has no such repo), by
    requests of `BATCH` repos (if on, like `prefetch`; else nothing). A failed request is sent
    once more; the repos GitHub still gave no answer for are absent (`unread`)."""
    if _is_off():
        return {}
    names = [name for name in names if parsing.is_repo(name)]  # a web candidate may have no repo
    found = {}

    def read(chunk: Sequence[str]) -> None:
        text_query = github_batch.query(chunk, body)
        whole = github_batch.answer(text_query)
        if not whole.get("data"):
            whole = github_batch.answer(text_query)
        data, gone = whole.get("data") or {}, repo_gate.not_found(whole.get("errors"))
        for i, name in enumerate(chunk):
            if isinstance(node := data.get(f"r{i}"), dict):
                found[name] = node
            elif f"r{i}" in gone:
                found[name] = {}

    github_batch.in_batches(names, read)
    return found


def unread(names: Sequence[str], found: Container[str]) -> list[str]:
    """The repos that were asked for and are not in `found`, the answer of a read above."""
    if _is_off():
        return []
    return [name for name in names if parsing.is_repo(name) and name not in found]


def unread_note(names: Sequence[str]) -> str:
    """The reason in `unavailable` for the repos of `unread`."""
    return f"not read, GitHub gave no answer: {', '.join(names)}"
