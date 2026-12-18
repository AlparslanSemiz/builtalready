"""The container images of the first candidates (network): which image runs a self-hosted service.

The rules are in `core.images`; this module reads the compose files, asks the registries whether an
image exists, and keeps the step within its budget. Only the command turns it on (`enable`).

- Compose files and the fork flag are read by GraphQL in their own batch (`repository_texts`), so a
  large compose file can never cost the manifests of `package_names`. These reads are not kept on
  disk, and they are skipped under the exam cache and without `gh` (`github_batch.read_nodes`);
  then only the owner's ghcr.io namespace is asked.
- Registries: ghcr.io (and lscr.io, its alias for linuxserver) by an anonymous pull token and one
  tag list; Docker Hub and quay.io by their repository records. The ghcr.io token is used in
  memory for the one tag request and is never stored, logged, cached or put into a note.
- Budget: `REQUESTS` registry requests per call of `add` (not per process: an exam runs many
  searches), and one wall deadline for the whole step (`TIME` seconds from the start of
  `package_names.add`). What is left is not checked, and `unavailable` says so. Every image is
  checked once per run; the facts (exists or not) are kept on disk.
- A failing registry is one note (`images/<registry>`); the other registries and the package names
  go on. The notes are side data and do not make the result incomplete."""

import concurrent.futures
import dataclasses
import hashlib
import threading
import time
import urllib.parse
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from builtalready.core import images, parsing
from builtalready.core.image_text import Image
from builtalready.infra import concurrency, disk_cache, errors, net
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import github_batch

COMPOSE_FILES = tuple(
    f"{folder}{name}.{kind}"
    for folder in ("", "docker/")
    for name in ("docker-compose", "compose")
    for kind in ("yml", "yaml")
)
TIME, REQUESTS, WORKERS = 3.0, 40, 8  # seconds per step; registry requests per step; at once
DAY = 24 * 3600
KEEP, MISSING_KEEP, DISK_MAX = 7 * DAY, DAY, 1024 * 1024  # seconds, seconds, bytes
STORE: dict[str, Path | None] = {"dir": None}
REGISTRY = {
    "ghcr.io": "ghcr.io",
    "lscr.io": "ghcr.io",
    "docker.io": "docker hub",
    "quay.io": "quay.io",
}
NOT_THERE = (401, 403, 404)  # a registry's answer for an image that does not exist (or is private)
DONE = "images_checked"  # internal mark: the judge's call already handled this candidate
Texts = dict[str, tuple[bool | None, list[str]]]  # repo → (is a fork, compose file texts)


def enable(directory: Path) -> None:
    """Turn the step on and keep the facts on disk (the command calls this)."""
    disk_cache.ensure_dir(directory)
    disk_cache.prune(directory, KEEP, DISK_MAX)
    STORE["dir"] = directory


def repository_texts(names: Sequence[str]) -> Texts:
    """Repo → (is it a fork, the texts of its compose files); {} if the step is off or GitHub's
    batch reads are (an unknown fork flag means: no image from the text)."""
    if STORE["dir"] is None:
        return {}
    nodes = github_batch.read_nodes(names, f"isFork {github_batch.blobs(COMPOSE_FILES)}")
    return {
        name: (
            fork if isinstance(fork := node.get("isFork"), bool) else None,
            list(github_batch.texts(node, COMPOSE_FILES).values()),
        )
        for name, node in nodes.items()
    }


class Skipped(Exception):
    """The image was not checked: the step ran out of time or requests (`reason`)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclasses.dataclass
class Step:
    """The budget of one call of `add`: a wall deadline (monotonic) and the requests left; the
    first failure of each registry."""

    deadline: float
    left: int
    failed: dict[str, str] = dataclasses.field(default_factory=dict)
    lock: threading.Lock = dataclasses.field(default_factory=threading.Lock)

    def take(self, registry: str) -> float:
        """Take one request; return the seconds it may last."""
        with self.lock:
            if (remaining := self.deadline - time.monotonic()) <= 0:
                raise Skipped("time")
            if self.left <= 0:
                raise Skipped("budget")
            if "429" in self.failed.get(registry, ""):
                raise Unavailable(self.failed[registry])  # not asked again in this step
            self.left -= 1
        return remaining

    def remaining(self) -> float:
        """Seconds left until the deadline."""
        return max(0.0, self.deadline - time.monotonic())

    def fail(self, registry: str, error: Unavailable) -> None:
        """Keep the first failure of the registry (one note per registry)."""
        with self.lock:
            self.failed.setdefault(registry, _reason(error))


def _reason(error: Unavailable) -> str:
    state = f"HTTP {error.http.state}: " if error.http.state else ""
    return f"{state}{errors.reason_of(error)}"[:120]


def add(
    candidates: Sequence[parsing.Candidate],
    texts: Future[Texts],
    started: float,
    readme: Callable[[str], str],
) -> dict[str, str]:
    """Write `images` to the candidates (if the step is on); return the notes for `unavailable`.
    A candidate that an earlier call handled is skipped (the judge asks for the leading one)."""
    chosen = [candidate for candidate in candidates if not candidate.get(DONE)]
    if STORE["dir"] is None or not chosen:
        return {}
    for candidate in chosen:
        candidate[DONE] = True
    step = Step(started + TIME, REQUESTS)
    with concurrency.pool(WORKERS) as pool:
        checks: dict[str, Future[bool]] = {}
        for candidate in chosen:
            _submit(pool, checks, images.owner_images(candidate["name"]), step)
        done, _ = concurrent.futures.wait([texts], timeout=step.remaining())
        known: Texts = texts.result() if done and not texts.exception() else {}
        own = [
            (c["name"], known[c["name"]][1])
            for c in chosen
            if known.get(c["name"], (0,))[0] is False
        ]
        named = _named(pool, own, readme, step)
        for found in named.values():
            _submit(pool, checks, [image for image, _ in found], step)
        concurrent.futures.wait(checks.values(), timeout=step.remaining())
    found = {name: bool(_result(future)) for name, future in checks.items()}
    for candidate in chosen:
        if entries := images.decide(candidate["name"], named.get(candidate["name"], []), found):
            candidate["images"] = entries
    return _notes(step, checks, texts.done())


def _submit(pool: Any, checks: dict[str, Future[bool]], found: list[Image], step: Step) -> None:
    for image in found:  # one check per image in this call (and once per run: `_exists`)
        if image.name not in checks:
            checks[image.name] = pool.submit(_exists, image, step)


def _named(
    pool: Any, own: list[tuple[str, list[str]]], readme: Callable[[str], str], step: Step
) -> dict[str, list[tuple[Image, str]]]:
    """Repo → the images its own text names (`images.stated`), for the repositories that are no
    fork, with their compose files; a README that does not arrive in time counts as empty."""
    reads = {name: pool.submit(_readme_text, readme, name) for name, _ in own}
    concurrent.futures.wait(reads.values(), timeout=step.remaining())
    return {
        name: images.stated(_result(reads[name]) or "", compose, name, fork=False)
        for name, compose in own
    }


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


def _notes(step: Step, checks: dict[str, Future[bool]], texts_in_time: bool) -> dict[str, str]:
    with step.lock:  # a late check may still be running
        notes = {f"images/{registry}": reason for registry, reason in step.failed.items()}
    reasons = [
        "time"
        if not future.done() or future.cancelled()
        else getattr(future.exception(), "reason", "")
        for future in checks.values()
        if not future.done() or future.cancelled() or isinstance(future.exception(), Skipped)
    ]
    late = [f"{count} images not checked"] if (count := reasons.count("time")) else []
    late += [] if texts_in_time else ["compose files not read"]
    if late:
        notes["images/time"] = f"stopped after {TIME:g} s: {', '.join(late)}"
    if count := reasons.count("budget"):
        notes["images/budget"] = f"{REQUESTS} registry requests used: {count} images not checked"
    return notes


def _exists(image: Image, step: Step) -> bool:
    """Does the registry have the image (ghcr.io: with a tag; Docker Hub: updated in the last
    three years)? From disk if known, else asked once per run."""
    host = REGISTRY[image.host]
    namespace = "linuxserver" if image.host == "lscr.io" else image.namespace
    key = f"{host}/{namespace}/{image.repository}"
    file = STORE["dir"] and STORE["dir"] / hashlib.sha256(key.encode()).hexdigest()
    record = disk_cache.read(file, KEEP) if file else None
    if record and (record[0] == "1" or record[1] < MISSING_KEEP):
        return record[0] == "1"
    ask = ASK[host]
    try:
        answer = disk_cache.once(
            repr(("image", key)), lambda: "1" if ask(namespace, image.repository, step) else "0"
        )
    except Unavailable as error:
        step.fail(host, error)
        raise
    if file:
        disk_cache.write(file, answer)
    return answer == "1"


def _get(registry: str, address: str, step: Step, headers: dict[str, str] | None = None) -> Any:
    """The JSON object of one registry request; None if the image is not there."""
    try:
        with net.time_limit(step.take(registry)):
            return read_json(net.fetch(address, headers))
    except Unavailable as error:
        if error.http.state in NOT_THERE:
            return None
        raise


def _quoted(namespace: str, name: str) -> str:
    return f"{urllib.parse.quote(namespace, safe='')}/{urllib.parse.quote(name, safe='')}"


def _ghcr(namespace: str, name: str, step: Step) -> bool:
    """A pull token (anonymous, for public images), then the first tag. The token stays in this
    function: it is sent once and dropped."""
    path = _quoted(namespace, name)
    scope = urllib.parse.quote(f"repository:{path}:pull", safe=":/")
    answer = _get("ghcr.io", f"https://ghcr.io/token?scope={scope}", step)
    token = answer.get("token") if answer else None
    if not isinstance(token, str) or not token:
        return False
    tags = _get(
        "ghcr.io",
        f"https://ghcr.io/v2/{path}/tags/list?n=1",
        step,
        {"Authorization": f"Bearer {token}"},
    )
    return bool(tags) and isinstance(tags.get("tags"), list) and bool(tags["tags"])


def _docker_hub(namespace: str, name: str, step: Step) -> bool:
    record = _get(
        "docker hub", f"https://hub.docker.com/v2/repositories/{_quoted(namespace, name)}/", step
    )
    if not record or record.get("is_private") is True:
        return False
    kinds = record.get("content_types")
    if isinstance(kinds, list) and ("helm" in kinds or (kinds and "image" not in kinds)):
        return False  # a Helm chart or another artifact
    return not images.is_stale(record.get("last_updated"), datetime.now(UTC).date())


def _quay(namespace: str, name: str, step: Step) -> bool:
    record = _get(
        "quay.io",
        f"https://quay.io/api/v1/repository/{_quoted(namespace, name)}?includeTags=false",
        step,
    )
    return (
        bool(record) and record.get("is_public") is True and record.get("kind", "image") == "image"
    )


ASK: dict[str, Callable[[str, str, Step], bool]] = {
    "ghcr.io": _ghcr,
    "docker hub": _docker_hub,
    "quay.io": _quay,
}
