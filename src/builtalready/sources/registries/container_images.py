"""The container images of the first candidates (network): which image runs a self-hosted service.

The rules are in `images`, the registry requests in `image_registries`; this module reads the
compose files and keeps the step within its budget. Only the command turns it on (`enable`).

- Compose files: only the fixed names of `COMPOSE_FILES`, no walk through the folders. They and the
  fork flag are read by GraphQL in their own batch (`repository_texts`), so a large compose file can
  never cost the manifests of `package_names`. They are not kept on disk. Under the exam cache and
  without `gh` they are skipped (`github_files.read_nodes`), and only the owner's ghcr.io namespace
  is asked.
- Budget: `REQUESTS` registry requests and `TIME` seconds per step, from the start of
  `package_names.add`. A judged search has two steps: the judge's look at the leading candidate,
  then the first candidates; the second skips a candidate whose checks the first finished.
- Notes in `unavailable`: what the budget left unchecked (`images/time`, `images/budget`), compose
  files that cannot be read (`images/compose`), and a failing registry (`images/<registry>`), which
  stops neither the others nor the package names. They are side data and do not make the result
  incomplete."""

import concurrent.futures
import json
import re
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures, Side
from builtalready.core.install import images
from builtalready.core.install.image_text import Image
from builtalready.core.judgment import services
from builtalready.core.texts import repo_files
from builtalready.infra import concurrency, disk_cache, errors
from builtalready.sources import remote_search
from builtalready.sources.github import github_files
from builtalready.sources.registries import image_registries
from builtalready.sources.registries.image_registries import STORE, Skipped, Step

COMPOSE_FILES = (
    *(
        f"{folder}{name}.{kind}"
        for folder in ("", "docker/")
        for name in ("docker-compose", "compose")
        for kind in ("yml", "yaml")
    ),
    "compose.latest.yaml",  # a pull-only file next to a `build:` one
    "docker-compose.prod.yml",
)
COMPOSE_NAME = re.compile(r"compose[\w.-]*\.ya?ml$")
LINKED = 2  # files read from a folder that the README links to
TIME = 3.0  # seconds per step
REQUESTS = 40  # registry requests per step
WORKERS = 8  # checks at once
DONE = "images_checked"  # internal mark: an earlier step finished the checks of this candidate
LATE = "compose files and READMEs not read"
Texts = dict[str, tuple[bool | None, list[str]]]  # repo → (is a fork, compose file texts)
Checks = dict[str, Future[bool]]  # image name → its check


class _Outcome(NamedTuple):
    """What one step asked and read."""

    checks: Checks
    named: dict[str, list[images.Found]]  # repo → the images its own text names
    problem: str  # why the compose files are missing, else ""
    unread: set[str]  # repos whose README did not arrive in time


def enable(directory: Path) -> None:
    """Turn the step on and keep the facts on disk (the command calls this)."""
    disk_cache.ensure_dir(directory)
    disk_cache.prune(directory, image_registries.KEEP, image_registries.DISK_MAX)
    STORE["dir"] = directory


def repository_texts(names: Sequence[str]) -> Texts:
    """Repo → (is it a fork, the texts of its compose files); {} if the step is off or GitHub's
    batch reads are (an unknown fork flag means: no image from the text). A repo that could not
    be read is absent."""
    if STORE["dir"] is None:
        return {}
    nodes = github_files.read_nodes(names, f"isFork {repo_files.fields(COMPOSE_FILES)}")
    return {
        name: (
            fork if isinstance(fork := node.get("isFork"), bool) else None,
            list(github_files.texts(node, COMPOSE_FILES).values()),
        )
        for name, node in nodes.items()
    }


def linked_compose_files(repo: str, readme: str) -> list[str]:
    """The texts of up to `LINKED` compose files in the place that the README links to; for a
    folder its first ones by length of name (`docker-compose.yml` before a variant)."""
    if not (paths := services.compose_paths(readme, repo)):
        return []
    path = paths[0]
    try:
        if not path.endswith((".yml", ".yaml")):
            listed = json.loads(remote_search.read_github(f"repos/{repo}/contents/{path}"))
            files = [str(item["path"]) for item in listed if item.get("type") == "file"]
            files = [file for file in files if COMPOSE_NAME.search(file)]
        else:
            files = [path]
        return [
            remote_search.read_github(f"repos/{repo}/contents/{file}", raw=True)
            for file in sorted(files, key=len)[:LINKED]
        ]
    except (*errors.ERRORS, TypeError, KeyError, AttributeError):
        return []


def add(
    candidates: Sequence[Candidate],
    texts: Future[Texts],
    started: float,
    readme: Callable[[str], str],
) -> Failures:
    """Write `images` to the candidates (if the step is on); return the notes for `unavailable`.
    A candidate whose checks an earlier step finished is skipped (the judge asks for the leading
    one); one is marked finished only if its texts came and all its checks really ended."""
    chosen = [candidate for candidate in candidates if not candidate.get(DONE)]
    if STORE["dir"] is None or not chosen:
        return {}
    step = Step(started + TIME, REQUESTS)
    outcome = _check(chosen, texts, readme, step)
    _write(chosen, outcome)
    return _notes(step, outcome.checks, outcome.problem, len(outcome.unread))


def _check(
    chosen: list[Candidate],
    texts: Future[Texts],
    readme: Callable[[str], str],
    step: Step,
) -> _Outcome:
    """Ask the registries: first the owner's own images, then the images that the compose files
    and READMEs name."""
    with concurrency.pool(WORKERS) as pool:
        checks: Checks = {}
        for candidate in chosen:
            _submit(pool, checks, images.owner_images(candidate["name"]), step)
        known, problem = _read_texts(texts, step, [candidate["name"] for candidate in chosen])
        own = []  # (repo, compose file texts) of the repositories known to be no fork
        for candidate in chosen:
            name = candidate["name"]
            fork, compose = known.get(name, (None, []))
            if fork is False:
                own.append((name, compose))
        named, unread = _stated_images(pool, own, readme, step)
        for found in named.values():
            _submit(pool, checks, [image for image, _ in found], step)
        concurrent.futures.wait(checks.values(), timeout=step.remaining())
    return _Outcome(checks, named, problem, unread)


def _write(chosen: list[Candidate], outcome: _Outcome) -> None:
    """Write `images` to each candidate and mark those whose checks are finished."""
    exists = {name: bool(_result(check)) for name, check in outcome.checks.items()}
    for candidate in chosen:
        name = candidate["name"]
        named = outcome.named.get(name, [])
        if entries := images.decide(name, named, exists):
            candidate["images"] = entries
        mine = [*images.owner_images(name), *(image for image, _ in named)]
        finished = all(_finished(outcome.checks[image.name]) for image in mine)
        candidate[DONE] = not outcome.problem and name not in outcome.unread and finished


def _submit(pool: ThreadPoolExecutor, checks: Checks, found: list[Image], step: Step) -> None:
    """Start a check for each image that has none in this step (`exists` asks once per run)."""
    for image in found:
        if image.name not in checks:
            checks[image.name] = pool.submit(image_registries.exists, image, step)


def _read_texts(texts: Future[Texts], step: Step, names: list[str]) -> tuple[Texts, str]:
    """(the compose files and fork flags, what went wrong: `LATE`, the reason of a failure, or
    "" if they came in time)."""
    done, _ = concurrent.futures.wait([texts], timeout=step.remaining())
    if not done:
        return {}, LATE
    if error := texts.exception():
        return {}, f"compose files not read: {errors.reason_of(error)}"[:120]
    if unread := github_files.unread(names, texts.result()):
        return texts.result(), f"compose files {github_files.unread_note(unread)}"
    return texts.result(), ""


def _stated_images(
    pool: ThreadPoolExecutor,
    own: list[tuple[str, list[str]]],
    readme: Callable[[str], str],
    step: Step,
) -> tuple[dict[str, list[images.Found]], set[str]]:
    """(repo → the images its own text names (`images.stated`), the repos whose README did not
    arrive in time), for `own`: repositories that are no fork, with their compose files. A README
    that did not arrive counts as empty."""
    if step.remaining() <= 0:
        return {}, {name for name, _ in own}
    reads = {name: pool.submit(_readme_text, readme, name) for name, _ in own}
    concurrent.futures.wait(reads.values(), timeout=step.remaining())
    named = {
        name: images.stated(_result(reads[name]) or "", compose, name, fork=False)
        for name, compose in own
    }
    return named, {name for name, read in reads.items() if not read.done()}


def _readme_text(readme: Callable[[str], str], name: str) -> str:
    try:
        return readme(name)
    except errors.ERRORS:
        return ""  # `package_names` notes a README that cannot be read


def _result[T](future: Future[T]) -> T | None:
    """The answer; None if it did not come in time or failed (time, budget, registry failure)."""
    if not future.done() or future.cancelled() or future.exception():
        return None
    return future.result()


def _finished(check: Future[bool]) -> bool:
    """Did the check end (an answer or a registry failure), not stop for time or budget?"""
    done = check.done() and not check.cancelled()
    return done and not isinstance(check.exception(), Skipped)


def _notes(step: Step, checks: Checks, problem: str, unread: int) -> Failures:
    """The notes for `unavailable`: failing registries, what the budget left out, unread files."""
    with step.lock:  # a late check may still be running
        notes: Failures = {Side("images", name): why for name, why in step.failed.items()}
    reasons = [_stop_reason(check) for check in checks.values() if not _finished(check)]
    late = []
    if count := reasons.count("time"):
        late.append(f"{count} images not checked")
    if problem == LATE:
        late.append(LATE)
    if unread:
        late.append(f"{unread} READMEs not read")
    if late:
        notes[Side("images", "time")] = f"stopped after {TIME:g} s: {', '.join(late)}"
    if problem and problem != LATE:
        notes[Side("images", "compose")] = problem
    if count := reasons.count("budget"):
        notes[Side("images", "budget")] = (
            f"{REQUESTS} registry requests used: {count} images not checked"
        )
    return notes


def _stop_reason(check: Future[bool]) -> str:
    """Why an unfinished check did not end: "time" or "budget"."""
    if not check.done() or check.cancelled():
        return "time"
    return getattr(check.exception(), "reason", "")
