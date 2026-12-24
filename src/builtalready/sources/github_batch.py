"""Batched and persistent GitHub repo reads (speed and core allowance). Repo measures and READMEs
are kept in the user cache (`METRIC_TTL`, `README_TTL`; `MISSING_TTL` for GitHub's 404 "missing"
answer). Measures are read first in batches by GraphQL (`prefetch`: `BATCH` repos per request, with
its own point allowance, so the REST core allowance is not used) and converted to the shape of a
REST repo object (`rest_shape`), so callers see the same parsing. GitHub's NOT_FOUND is kept as
"missing" like a REST 404; any other repo GraphQL does not give is read one by one by REST. Only
the command turns this on (`enable`); the exam cache (`--cache`) and the tests see the old path."""

import contextlib
import functools
import hashlib
import json
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from builtalready.core import parsing, repo_gate
from builtalready.infra import concurrency, disk_cache, github_cli, net
from builtalready.infra.net import FORMAT_ERRORS, Unavailable, read_json

DAY = 24 * 3600
METRIC_TTL, README_TTL, MISSING_TTL = 7 * DAY, 30 * DAY, DAY  # seconds
# Repos per GraphQL request (1 point of 5,000 an hour). GitHub answers small requests at the same
# time much faster: 40 repos took 5.5 to 7.1 s in one request and 1.3 to 1.6 s in eight.
BATCH = 5
DISK_MAX = 50 * 1024 * 1024  # bytes: pruned at start (oldest first)
REPO = re.compile(r"repos/([\w.-]+/[\w.-]+)(/readme)?")
FIELDS = (
    "nameWithOwner url description homepageUrl stargazerCount createdAt pushedAt isArchived "
    "isFork parent { nameWithOwner pushedAt isArchived } owner { __typename } "
    "licenseInfo { spdxId } primaryLanguage { name } repositoryTopics(first: 20) { nodes { topic "
    "{ name } } } issues(states: OPEN) { totalCount } pullRequests(states: OPEN) { totalCount } "
    "latestRelease { publishedAt }"
)
LINK = re.compile(r"[\w@.+-]*[/.][\w@./+-]*")  # one bare path: packages/zod/README.md
RELEASE = "latest_release_at"  # only in records of the batched read: one without it is read again
PERSISTENT: dict[str, Path | None] = {"dir": None}
COUNTER = {"graphql": 0, "disk": 0}


def enable(directory: Path) -> None:
    """Turn on the persistent cache and batch reads (the command calls this); prune old records."""
    disk_cache.ensure_dir(directory)
    disk_cache.prune(directory, README_TTL, DISK_MAX)
    PERSISTENT["dir"] = directory


def key(path: str, param: dict[str, str | int] | None, raw: bool) -> str:
    """Run cache key (`remote_search.read_github` and the batch read use the same key)."""
    return repr(("github", path, sorted((param or {}).items()), raw))


def disk_file(path: str, raw: bool) -> Path | None:
    """The disk record of a repo read (without suffix), or None when the cache is off."""
    directory = PERSISTENT["dir"]
    if directory is None or disk_cache.STATE["dir"] is not None or not REPO.fullmatch(path):
        return None
    return directory / hashlib.sha256(f"{path}|{raw}".encode()).hexdigest()


def is_link(text: str) -> bool:
    """Is the text of a file only a path? GraphQL gives a symbolic link as its target's path."""
    return LINK.fullmatch(text.strip()) is not None


def persistent(path: str, raw: bool, fetch: Callable[[], str]) -> str:
    """Repo measures or README: fresh from disk, else `fetch` (network) and then to disk. A 404 is
    kept as "missing" for `MISSING_TTL` and raises `Unavailable` (404) again. No other error is
    stored. A README record that is only a link (`is_link`) counts as not read."""
    if (file := disk_file(path, raw)) is None:
        return fetch()
    ttl = README_TTL if path.endswith("/readme") else METRIC_TTL
    record = disk_cache.read(file.with_suffix(".txt"), ttl)
    if record is not None and not is_link(record[0]):
        COUNTER["disk"] += 1
        return record[0]
    if disk_cache.read(file.with_suffix(".missing"), MISSING_TTL) is not None:
        COUNTER["disk"] += 1
        raise Unavailable("not on GitHub (cached for 1 day)", None, net.Http(404))
    try:
        text = fetch()
    except Unavailable as error:
        if error.http.state == 404:
            disk_cache.write(file.with_suffix(".missing"), "")
        raise
    disk_cache.write(file.with_suffix(".txt"), text)
    return text


def rest_shape(repo: dict) -> dict:
    """GraphQL repo node to the fields of a REST repo object that `parsing.candidate_from_repo`
    reads (as in REST: the open count is open issues + open PRs, topics are sorted by name), and
    the date of GitHub's latest release, which REST gives only on another endpoint."""
    topics = [
        node["topic"]["name"] for node in (repo.get("repositoryTopics") or {}).get("nodes", [])
    ]
    license_, parent = repo.get("licenseInfo"), repo.get("parent")
    return {
        "full_name": repo.get("nameWithOwner"),
        "html_url": repo.get("url"),
        "description": repo.get("description"),
        "stargazers_count": repo.get("stargazerCount"),
        "pushed_at": repo.get("pushedAt"),
        "created_at": repo.get("createdAt"),
        "homepage": repo.get("homepageUrl"),
        "archived": repo.get("isArchived"),
        "fork": repo.get("isFork"),
        "parent": {
            "full_name": parent.get("nameWithOwner"),
            "pushed_at": parent.get("pushedAt"),
            "archived": parent.get("isArchived"),
        }
        if isinstance(parent, dict)
        else None,
        "owner": {"type": (repo.get("owner") or {}).get("__typename")},
        "license": {"spdx_id": license_.get("spdxId")} if isinstance(license_, dict) else None,
        "language": (repo.get("primaryLanguage") or {}).get("name"),
        "topics": sorted(topics),
        "open_issues_count": repo["issues"]["totalCount"] + repo["pullRequests"]["totalCount"],
        RELEASE: (repo.get("latestRelease") or {}).get("publishedAt"),  # always there, maybe None
    }


README_NAMES = ("README.md", "readme.md", "README.rst", "README")  # like REST /readme: first found
README_FRAGMENT = " ".join(
    f'k{i}: object(expression: "HEAD:{name}") {{ ... on Blob {{ text }} }}'
    for i, name in enumerate(README_NAMES)
)


def query(names: Sequence[str], body: str | None = None) -> str:
    """One GraphQL query for names (already checked by `parsing.is_repo`): nodes with the alias
    `r<i>`. Without `body` it asks for the repo measures (`FIELDS`), with `body` for those fields
    (README objects)."""
    chunks = []
    for i, name in enumerate(names):
        owner, given_name = name.split("/")
        chunks.append(
            f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(given_name)})"
        )
    if body is not None:
        return "query { " + " ".join(f"{head} {{ {body} }}" for head in chunks) + " }"
    nodes = " ".join(f"{head} {{ ...d }}" for head in chunks)
    return f"query {{ {nodes} }} fragment d on Repository {{ {FIELDS} }}"


def graphql(text_query: str) -> dict:
    """One GraphQL request: `data` (also on a partial error) or {} if the request failed."""
    data = answer(text_query).get("data")
    return data if isinstance(data, dict) else {}


def answer(text_query: str) -> dict:
    """One GraphQL request: the whole answer, with `errors` (each names its alias in `path` and
    its `type`, such as NOT_FOUND); {} if the request failed."""
    with net.in_turn():
        try:
            text = github_cli.gh(
                "api", "graphql", "-f", f"query={text_query}", timeout=net.DEFAULT_TIMEOUT
            )
        except (OSError, subprocess.SubprocessError) as error:  # a partial error still has `data`
            text = str(getattr(error, "output", "") or "")
    COUNTER["graphql"] += 1
    try:
        whole = read_json(text)
    except (Unavailable, *FORMAT_ERRORS):
        return {}
    return whole if isinstance(whole, dict) else {}


def in_batches[T](names: Sequence[str], read: Callable[[Sequence[str]], T]) -> list[T]:
    """`read` for every `BATCH` names, at the same time (`net.in_turn` limits how many)."""
    parts = [names[i : i + BATCH] for i in range(0, len(names), BATCH)]
    jobs = [functools.partial(read, part) for part in parts]
    return [future.result() for future in concurrency.run_concurrently(jobs)]


def _batch_read(names: Sequence[str]) -> tuple[dict[str, str], set[str]]:
    """Repo measures: name to JSON text in REST shape (no or broken node: name is absent; the REST
    path reads it), and the names GitHub has not (a null node with its NOT_FOUND error)."""
    whole, output, absent = answer(query(names)), {}, set()
    data, gone = whole.get("data"), repo_gate.not_found(whole.get("errors"))
    data = data if isinstance(data, dict) else {}
    for i, name in enumerate(names):
        if f"r{i}" in gone and data.get(f"r{i}", False) is None:
            absent.add(name)
        with contextlib.suppress(*FORMAT_ERRORS, TypeError):
            output[name] = json.dumps(rest_shape(data[f"r{i}"]), ensure_ascii=False)
    return output, absent


def readme_text(node: object) -> str | None:
    """The first text of the README objects of a repo node (`README_NAMES` order), else None; also
    None if it is a symbolic link (the REST path follows it)."""
    if not isinstance(node, dict):
        return None
    for i in range(len(README_NAMES)):
        blob = node.get(f"k{i}")
        if isinstance(blob, dict) and isinstance(text := blob.get("text"), str):
            return None if is_link(text) else text
    return None


def _missing(names: Sequence[str], raw: bool) -> tuple[list[str], set[str]]:
    """Names with a fresh disk record go to the run cache; the others are returned, and apart
    (lower case) those "missing" (404) on disk: the REST path raises that 404 again. A measures
    record without `RELEASE` (written by REST or an earlier version) counts as not read."""
    missing, gone = [], set()
    for name in dict.fromkeys(raw_name for raw_name in names if parsing.is_repo(raw_name)):
        path = f"repos/{name}" + ("/readme" if raw else "")
        try:
            text = persistent(path, raw, _not_on_disk)
            if raw or has_release_field(text):
                disk_cache.put(key(path, None, raw), text)
            else:
                missing.append(name)
        except Unavailable as error:
            if error.http.state != 404:
                missing.append(name)
            else:
                gone.add(name.lower())
    return missing, gone


def has_release_field(text: str) -> bool:
    """Does a measures record come from the batched read (it has `RELEASE`)?"""
    with contextlib.suppress(*FORMAT_ERRORS):
        return RELEASE in json.loads(text)
    return False


def _put(path: str, raw: bool, text: str) -> None:
    """A batched answer over the disk record and the run cache (it may replace a REST record)."""
    if (file := disk_file(path, raw)) is not None:
        disk_cache.write(file.with_suffix(".txt"), text)
    disk_cache.put(key(path, None, raw), text, replace=True)


def prefetch(names: Sequence[str]) -> set[str]:
    """Put the measures of the repos into the run cache ahead of time (if on): fresh ones from
    disk, the rest by GraphQL requests of `BATCH` repos; what arrives is also written to disk. If
    it is off, `gh` is missing or GraphQL fails, nothing happens (the caller reads one by one by
    REST). Returns the names (lower case) GitHub clearly has not: NOT_FOUND now or before (kept
    as "missing" like a REST 404: a repo that comes back shows after `MISSING_TTL`)."""
    if PERSISTENT["dir"] is None or disk_cache.STATE["dir"] is not None:
        return set()
    missing, gone = _missing(names, False)
    if not net.is_installed():
        return gone
    for texts_, absent in in_batches(missing, _batch_read):
        for name, text in texts_.items():
            _put(f"repos/{name}", False, text)
        for name in absent:
            _mark_missing(name)
            gone.add(name.lower())
    return gone


def _mark_missing(name: str) -> None:
    """GitHub's "missing" on disk, without the record a fresh one would hide it behind."""
    if (file := disk_file(f"repos/{name}", False)) is not None:
        with contextlib.suppress(OSError):
            file.with_suffix(".txt").unlink(missing_ok=True)
        disk_cache.write(file.with_suffix(".missing"), "")


def prefetch_readmes(names: Sequence[str]) -> None:
    """Put the READMEs into the run cache ahead of time (if on, like `prefetch`): GraphQL requests
    with the name variants of `README_NAMES`. A repo where none is found
    (docs/README, README.markdown, no repo) is left to the single REST `/readme` path, where the
    404 gets its meaning."""
    if PERSISTENT["dir"] is None or disk_cache.STATE["dir"] is not None:
        return
    missing, _ = _missing(names, True)
    if not net.is_installed():
        return

    def read(chunk: Sequence[str]) -> None:
        data = graphql(query(chunk, README_FRAGMENT))
        for i, name in enumerate(chunk):
            if (text := readme_text(data.get(f"r{i}"))) is not None:
                _put(f"repos/{name}/readme", True, text)

    in_batches(missing, read)


def _not_on_disk() -> str:
    raise Unavailable("not on disk")
