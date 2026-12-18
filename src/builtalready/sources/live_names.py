"""Live check of the model's `owner/name` guesses that the local catalogs lack (a fork, a repository
renamed or made after the catalog froze, a small one). They are read in the batched GraphQL request
of `github_batch` (at most 8 names: 2 requests; measures kept on disk like the other reads) and
pass `repo_gate` to become candidates. GitHub's null node is "no such repository", kept on disk
like a REST 404. When the batched read is off (the exam, no `gh`) nothing is read, unless the
caller asks for the REST read one by one (`rest`: the judge's own check). Text from GitHub is
data: it fills candidate cells and is never followed."""

import contextlib
import functools
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, NamedTuple

from builtalready.core import parsing, repo_gate
from builtalready.infra import concurrency, disk_cache, errors, net
from builtalready.infra.net import FORMAT_ERRORS, Unavailable
from builtalready.sources import enrich, github_batch, remote_search

Repo = dict[str, Any] | None  # None: GitHub has no such repository


class Checked(NamedTuple):
    """Lower-case given names: admitted (→ candidate under today's name), missing on GitHub,
    refused by the gate (→ reason). A name in none of them was not read."""

    admitted: dict[str, parsing.Candidate]
    missing: list[str]
    refused: dict[str, str]

    def settled(self) -> set[str]:
        """The names that GitHub answered for."""
        return {*self.admitted, *self.missing, *self.refused}


NONE = Checked({}, [], {})


def check(names: Sequence[str], rest: bool = False, batch: bool = True) -> Checked:
    """Read the `owner/name` guesses live (batched, unless `batch` is off because the batched
    read tried them already; with `rest` the rest one by one by REST) and sort them by the
    gate."""
    wanted = list({name.lower(): name for name in names if parsing.is_repo(name)}.values())
    repos = batched(wanted) if batch else {}
    if rest:
        repos |= _by_rest([name for name in wanted if name not in repos])
    return sort(repos, datetime.now(UTC).date())


def sort(repos: dict[str, Repo], today: date) -> Checked:
    """Admitted, missing and refused names (`repo_gate`)."""
    checked = Checked({}, [], {})
    for name, repo in repos.items():
        if repo is None:
            checked.missing.append(name.lower())
        elif reason := repo_gate.refusal(repo, today):
            checked.refused[name.lower()] = reason
        else:
            try:
                checked.admitted[name.lower()] = parsing.candidate_from_repo(repo)
            except ValueError:  # a malformed name from outside: not read
                continue
    return checked


def batched(names: Sequence[str]) -> dict[str, Repo]:
    """Records of the names by the batched read (fresh ones from disk); empty when it is off."""
    if github_batch.PERSISTENT["dir"] is None or disk_cache.STATE["dir"] is not None:
        return {}
    found: dict[str, Repo] = {}
    ask = []
    for name in names:
        try:
            record: Repo = _record(github_batch.persistent(f"repos/{name}", False, _not_on_disk))
        except Unavailable as error:
            record = None if error.http.state == 404 else {}
        except FORMAT_ERRORS:
            record = {}
        if record is None or "fork" in record:  # a record without the fork fields is read again
            found[name] = record
        else:
            ask.append(name)
    if ask and net.is_installed():
        size = github_batch.BATCH
        parts = [ask[i : i + size] for i in range(0, len(ask), size)]
        for future in concurrency.run_concurrently([functools.partial(_read, p) for p in parts]):
            found |= future.result()
    return found


def _read(names: Sequence[str]) -> dict[str, Repo]:
    """One GraphQL request; a failed request gives nothing (the names stay unread). Only a
    NOT_FOUND error of its alias makes a name missing; a null node for another reason (FORBIDDEN,
    a rate limit) leaves it unread. What arrives replaces the record on disk."""
    whole, found = github_batch.answer(github_batch.query(names)), {}
    data = whole.get("data")
    data = data if isinstance(data, dict) else {}
    gone = _not_found(whole.get("errors"))
    for i, name in enumerate(names):
        path, node = f"repos/{name}", data.get(f"r{i}", False)  # False: absent, not null
        if node is None and f"r{i}" in gone:
            store(path, None)
            found[name] = None
        elif isinstance(node, dict):
            try:
                text = json.dumps(github_batch.rest_shape(node), ensure_ascii=False)
            except FORMAT_ERRORS:
                continue
            store(path, text)
            disk_cache.put(github_batch.key(path, None, False), text)  # and for this run
            found[name] = json.loads(text)
    return found


def _not_found(errors_: object) -> set[str]:
    """The aliases that GitHub answered NOT_FOUND for."""
    if not isinstance(errors_, list):
        return set()
    return {
        str(error["path"][0])
        for error in errors_
        if isinstance(error, dict)
        and error.get("type") == "NOT_FOUND"
        and isinstance(error.get("path"), list)
        and len(error["path"]) == 1  # the alias itself, not a field inside it
    }


def store(path: str, text: str | None) -> None:
    """Write repo measures to disk over an older record, or with None GitHub's "missing" over it
    (`persistent` keeps a fresh record; the live check reads fields that older records lack).
    Readers look at the record first, so it goes before "missing" is written; "missing" goes only
    after the new record was written. A failure is not fatal: the next read asks again."""
    if (file := github_batch.disk_file(path, False)) is None:
        return
    record, missing = file.with_suffix(".txt"), file.with_suffix(".missing")
    if text is None:
        with contextlib.suppress(OSError):
            record.unlink(missing_ok=True)
        disk_cache.write(missing, "")
    elif not disk_cache.write(record, text):  # an empty note: written
        with contextlib.suppress(OSError):
            missing.unlink(missing_ok=True)


def _by_rest(names: Sequence[str]) -> dict[str, Repo]:
    """REST `repos/<name>` one by one, at the same time; an unreadable one is left out."""
    reads = [functools.partial(remote_search.read_github, f"repos/{name}") for name in names]
    found: dict[str, Repo] = {}
    for name, future in zip(names, concurrency.run_concurrently(reads), strict=True):
        try:
            record = _record(future.result())
        except errors.ERRORS as error:
            if enrich.is_not_found(error):
                found[name] = None
            continue
        if "fork" in record:  # a cached GraphQL record of before may lack it: not read
            found[name] = record
    return found


def _record(text: str) -> dict[str, Any]:
    record = json.loads(text)
    if not isinstance(record, dict):
        raise TypeError("not a repository object")
    return record


def _not_on_disk() -> str:
    raise Unavailable("not on disk")
