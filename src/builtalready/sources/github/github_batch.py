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

from builtalready.core import candidate_rows
from builtalready.core.selection import repo_gate
from builtalready.core.texts import repo_files
from builtalready.infra import concurrency, disk_cache, github_cli, net
from builtalready.infra.net import FORMAT_ERRORS, Unavailable, read_json

DAY = 24 * 3600  # seconds
METRIC_TTL = 7 * DAY
README_TTL = 30 * DAY
MISSING_TTL = DAY
# Repos per GraphQL request (1 point of 5,000 an hour). GitHub answers small requests at the same
# time much faster: 40 repos took 5.5 to 7.1 s in one request and 1.3 to 1.6 s in eight.
BATCH = 5
DISK_MAX = 50 * 1024 * 1024  # bytes: pruned at start (oldest first)
REPO = re.compile(r"repos/([\w.-]+/[\w.-]+)(/readme)?")
FIELDS = (
    "nameWithOwner url description homepageUrl stargazerCount createdAt pushedAt isArchived "
    "isPrivate isFork parent { nameWithOwner pushedAt isArchived } owner { __typename } "
    "licenseInfo { spdxId } primaryLanguage { name } repositoryTopics(first: 20) { nodes { topic "
    "{ name } } } issues(states: OPEN) { totalCount } pullRequests(states: OPEN) { totalCount } "
    "latestRelease { publishedAt tagName }"
)
UPLOAD = re.compile(r"(?i)^(?!v?\d)(?=.*(?:checkpoint|weights|dataset|models?\b|assets\b))")
# Every record names the query that wrote it. One of REST or of an earlier `FIELDS` lacks facts that
# the search shows, so it is read again (`is_current`), also after an upgrade.
QUERY = "batched_query"
QUERY_ID = hashlib.sha256(FIELDS.encode()).hexdigest()[:12]
PERSISTENT: dict[str, Path | None] = {"dir": None}  # `enable` sets it when a command starts


def enable(directory: Path) -> None:
    """Turn on the persistent cache and batch reads (the command calls this); prune old records."""
    disk_cache.ensure_dir(directory)
    disk_cache.prune(directory, README_TTL, DISK_MAX)
    PERSISTENT["dir"] = directory


def is_on() -> bool:
    """Are the persistent cache and the batched read in use? Not before `enable`, and not under
    the exam cache."""
    return PERSISTENT["dir"] is not None and disk_cache.STATE["dir"] is None


def key(path: str, param: dict[str, str | int] | None, raw: bool) -> str:
    """Run cache key (`remote_search.read_github` and the batch read use the same key)."""
    return repr(("github", path, sorted((param or {}).items()), raw))


def disk_file(path: str, raw: bool) -> Path | None:
    """The disk record of a repo read (without suffix), or None when the cache is off."""
    directory = PERSISTENT["dir"]
    if directory is None or not is_on() or not REPO.fullmatch(path):
        return None
    kind = "public" if raw else raw  # texts that were stored before private ones were refused
    return directory / hashlib.sha256(f"{path}|{kind}".encode()).hexdigest()


def persistent(path: str, raw: bool, fetch: Callable[[], str]) -> str:
    """Repo measures or README: fresh from disk, else `fetch` (network) and then to disk. A 404 is
    kept as "missing" for `MISSING_TTL` and raises `Unavailable` (404) again. No other error is
    stored. A README record that is only a link (`repo_files.looks_like_link`) counts as not
    read. A README has line feeds only, also one that an earlier version stored."""
    clean = repo_files.unix_lines if raw else str
    if (file := disk_file(path, raw)) is None:
        return clean(fetch())
    ttl = README_TTL if path.endswith("/readme") else METRIC_TTL
    record = disk_cache.read(file.with_suffix(".txt"), ttl)
    if record is not None and not repo_files.looks_like_link(record[0]):
        return clean(record[0])
    if disk_cache.read(file.with_suffix(".missing"), MISSING_TTL) is not None:
        raise Unavailable("not on GitHub (cached for 1 day)", None, net.Http(404))
    try:
        text = clean(fetch())
    except Unavailable as error:
        if error.http.state == 404:
            disk_cache.write(file.with_suffix(".missing"), "")
        raise
    disk_cache.write(file.with_suffix(".txt"), text)
    return text


def rest_shape(repo: dict) -> dict:
    """GraphQL repo node to the fields of a REST repo object that
    `candidate_rows.candidate_from_repo` reads (as in REST: the open count is open issues + open
    PRs, topics are sorted by name), and the date of GitHub's latest release, which REST gives
    only on another endpoint."""
    topics = [
        node["topic"]["name"] for node in (repo.get("repositoryTopics") or {}).get("nodes", [])
    ]
    license_ = repo.get("licenseInfo")
    return {
        "full_name": repo.get("nameWithOwner"),
        "html_url": repo.get("url"),
        "description": repo.get("description"),
        "stargazers_count": repo.get("stargazerCount"),
        "pushed_at": repo.get("pushedAt"),
        "created_at": repo.get("createdAt"),
        "homepage": repo.get("homepageUrl"),
        "archived": repo.get("isArchived"),
        "private": repo.get("isPrivate"),
        "fork": repo.get("isFork"),
        "parent": _rest_parent(repo.get("parent")),
        "owner": {"type": (repo.get("owner") or {}).get("__typename")},
        "license": {"spdx_id": license_.get("spdxId")} if isinstance(license_, dict) else None,
        "language": (repo.get("primaryLanguage") or {}).get("name"),
        "topics": sorted(topics),
        "open_issues_count": repo["issues"]["totalCount"] + repo["pullRequests"]["totalCount"],
        "latest_release_at": _released(repo.get("latestRelease") or {}),
        QUERY: QUERY_ID,
    }


def _released(release: dict) -> str | None:
    """The date of the latest release; None for an upload of data (`onnx_checkpoints` of homr)."""
    return None if UPLOAD.search(str(release.get("tagName") or "")) else release.get("publishedAt")


def _rest_parent(parent: object) -> dict | None:
    """The repository a fork comes from, in REST shape."""
    if not isinstance(parent, dict):
        return None
    return {
        "full_name": parent.get("nameWithOwner"),
        "pushed_at": parent.get("pushedAt"),
        "archived": parent.get("isArchived"),
    }


README_NAMES = ("README.md", "readme.md", "README.rst", "README")  # like REST /readme: first found
README_FRAGMENT = repo_files.fields(README_NAMES)


def query(names: Sequence[str], body: str | None = None) -> str:
    """One GraphQL query for names (already checked by `candidate_rows.is_repo`): nodes with the
    alias `r<i>`. Without `body` it asks for the repo measures (`FIELDS`), with `body` for those
    fields (README objects)."""
    chunks = []
    for i, name in enumerate(names):
        owner, given_name = name.split("/")
        chunks.append(
            f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(given_name)})"
        )
    if body is not None:
        parts = (f"{head} {{ isPrivate {body} }}" for head in chunks)
        return "query { " + " ".join(parts) + " }"
    nodes = " ".join(f"{head} {{ ...d }}" for head in chunks)
    return f"query {{ {nodes} }} fragment d on Repository {{ {FIELDS} }}"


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
    try:
        whole = read_json(text)
    except (Unavailable, *FORMAT_ERRORS):
        return {}
    return whole if isinstance(whole, dict) else {}


def is_private(node: dict) -> bool:
    """Is it a private repository that the user's login can see? For this tool it does not exist:
    neither its name nor its texts may reach a result or a model (every `query` asks for this)."""
    return node.get("isPrivate") is True


def nodes(whole: dict, names: Sequence[str]) -> dict[str, dict | None]:
    """The repositories of an `answer` to `query(names)`: name -> its node, or None if GitHub says
    that there is none (a NOT_FOUND error of its alias) or if it is private (`is_private`). A name
    whose node is null for another
    reason (FORBIDDEN, a rate limit) or missing is left out: it was not read."""
    data, gone = whole.get("data"), repo_gate.not_found(whole.get("errors"))
    data = data if isinstance(data, dict) else {}
    found: dict[str, dict | None] = {}
    for i, name in enumerate(names):
        node = data.get(f"r{i}", False)  # False: absent, not null
        if isinstance(node, dict):
            found[name] = None if is_private(node) else node
        elif node is None and f"r{i}" in gone:
            found[name] = None
    return found


def in_batches[T](names: Sequence[str], read: Callable[[Sequence[str]], T]) -> list[T]:
    """`read` for every `BATCH` names, at the same time (`net.in_turn` limits how many)."""
    parts = [names[i : i + BATCH] for i in range(0, len(names), BATCH)]
    jobs = [functools.partial(read, part) for part in parts]
    return [future.result() for future in concurrency.run_concurrently(jobs)]


def _batch_read(names: Sequence[str]) -> tuple[dict[str, str], set[str]]:
    """Repo measures: name to JSON text in REST shape (no or broken node: name is absent; the REST
    path reads it), and the names GitHub has not (a null node with its NOT_FOUND error)."""
    output, absent = {}, set()
    for name, node in nodes(answer(query(names)), names).items():
        if node is None:
            absent.add(name)
            continue
        with contextlib.suppress(*FORMAT_ERRORS, TypeError):
            output[name] = json.dumps(rest_shape(node), ensure_ascii=False)
    return output, absent


def readme_text(node: object) -> str | None:
    """The first text of the README objects of a repo node (`README_NAMES` order), else None; also
    None if it is a symbolic link (the REST path follows it)."""
    return next(iter(repo_files.texts(node, README_NAMES).values()), None)


def _missing(names: Sequence[str], raw: bool) -> tuple[list[str], set[str]]:
    """Names with a fresh disk record go to the run cache; the others are returned, and apart
    (lower case) those "missing" (404) on disk: the REST path raises that 404 again. A measures
    record that is not current (`is_current`) counts as not read."""
    missing, gone = [], set()
    repos = [name for name in names if candidate_rows.is_repo(name)]
    for name in dict.fromkeys(repos):
        path = f"repos/{name}" + ("/readme" if raw else "")
        try:
            text = persistent(path, raw, _not_on_disk)
            if raw or is_current(json.loads(text)):
                disk_cache.put(key(path, None, raw), text)
            else:
                missing.append(name)
        except FORMAT_ERRORS:  # a damaged record
            missing.append(name)
        except Unavailable as error:
            if error.http.state != 404:
                missing.append(name)
            else:
                gone.add(name.lower())
    return missing, gone


def is_current(record: object) -> bool:
    """Does a measures record come from today's batched query, with every field of `FIELDS`?"""
    return isinstance(record, dict) and record.get(QUERY) == QUERY_ID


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
    if not is_on():
        return set()
    missing, gone = _missing(names, False)
    if not net.is_installed():
        return gone
    for records, absent in in_batches(missing, _batch_read):
        for name, text in records.items():
            _put(f"repos/{name}", False, text)
        for name in absent:
            forget(name)
            gone.add(name.lower())
    return gone


def forget(name: str) -> None:
    """A repository that is gone or private now: GitHub's "missing" on disk instead of its measures
    and README, which a fresh record would hide it behind."""
    for path, raw in ((f"repos/{name}", False), (f"repos/{name}/readme", True)):
        if (file := disk_file(path, raw)) is not None:
            with contextlib.suppress(OSError):
                file.with_suffix(".txt").unlink(missing_ok=True)
            disk_cache.write(file.with_suffix(".missing"), "")


def prefetch_readmes(names: Sequence[str]) -> None:
    """Put the READMEs into the run cache ahead of time (if on, like `prefetch`): GraphQL requests
    with the name variants of `README_NAMES`. A repo where none is found
    (docs/README, README.markdown, no repo) is left to the single REST `/readme` path, where the
    404 gets its meaning."""
    if not is_on():
        return
    missing, _ = _missing(names, True)
    if not net.is_installed():
        return

    def read(chunk: Sequence[str]) -> None:
        for name, node in nodes(answer(query(chunk, README_FRAGMENT)), chunk).items():
            if node is None:
                forget(name)
            elif (text := readme_text(node)) is not None:
                _put(f"repos/{name}/readme", True, text)

    in_batches(missing, read)


def _not_on_disk() -> str:
    raise Unavailable("not on disk")
