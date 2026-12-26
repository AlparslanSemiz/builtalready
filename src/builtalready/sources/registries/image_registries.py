"""Does a registry have a container image (network)? ghcr.io, Docker Hub and quay.io.

It works within the budget of one image step (`Step`); the rules are in `images`, the step in
`container_images`.

- ghcr.io (and lscr.io, its alias for linuxserver): an anonymous pull token, then one tag list.
  Docker Hub and quay.io: their repository records.
- The token is used in memory for the one tag request and is never stored, logged, cached or put
  into a note. Every request connects to public addresses only and never follows a redirect to
  another host (`net_opener.public_only(same_host=True)`), so it cannot travel beyond ghcr.io.
- Every image is checked once per run; the facts (exists or not) are kept on disk. A check that
  another step started and that ran out of that step's time is asked again."""

import dataclasses
import hashlib
import threading
import time
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from builtalready.core.install import images
from builtalready.core.install.image_text import Image
from builtalready.infra import disk_cache, errors, net, net_opener
from builtalready.infra.net import Unavailable, read_json

DAY = 24 * 3600  # seconds
KEEP = 7 * DAY  # a found image
MISSING_KEEP = DAY  # an image that is not there
DISK_MAX = 1024 * 1024  # bytes
STORE: dict[str, Path | None] = {"dir": None}  # `container_images.enable` sets it; None: step off
REGISTRY = {
    "ghcr.io": "ghcr.io",
    "lscr.io": "ghcr.io",
    "docker.io": "docker hub",
    "quay.io": "quay.io",
}
NOT_THERE = (401, 403, 404)  # a registry's answer for an image that does not exist (or is private)


class Skipped(Exception):
    """The image was not checked: the step ran out of time or requests (`reason`)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclasses.dataclass
class Step:
    """The budget of one image step: a wall deadline (monotonic) and the requests left; the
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

    def has_room(self) -> bool:
        """Are time and requests left?"""
        with self.lock:
            return self.left > 0 and self.deadline > time.monotonic()

    def fail(self, registry: str, error: Unavailable) -> None:
        """Keep the first failure of the registry (one note per registry)."""
        with self.lock:
            self.failed.setdefault(registry, _reason(error))


def _reason(error: Unavailable) -> str:
    state = f"HTTP {error.http.state}: " if error.http.state else ""
    return f"{state}{errors.reason_of(error)}"[:120]


def exists(image: Image, step: Step) -> bool:
    """Does the registry have the image (ghcr.io: with a tag; Docker Hub: updated in the last
    three years)? From disk if known, else asked once per run."""
    host = REGISTRY[image.host]
    key = f"{host}/{image.namespace}/{image.repository}"
    file = STORE["dir"] and STORE["dir"] / hashlib.sha256(key.encode()).hexdigest()
    record = disk_cache.read(file, KEEP) if file else None
    if record and (record[0] == "1" or record[1] < MISSING_KEEP):
        return record[0] == "1"
    try:
        answer = _once(key, lambda: ASK[host](image.namespace, image.repository, step), step)
    except Unavailable as error:
        step.fail(host, error)
        raise
    if file:
        disk_cache.write(file, answer)
    return answer == "1"


def _once(key: str, ask: Callable[[], bool], step: Step) -> str:
    """The answer from the run memory. If the check that another step started ran out of that
    step's time or requests, this step asks again (an error is not kept in the memory)."""

    def run() -> str:
        return "1" if ask() else "0"

    try:
        return disk_cache.once(repr(("image", key)), run)
    except Skipped:
        if not step.has_room():
            raise
        return disk_cache.once(repr(("image", key)), run)


def _get(registry: str, address: str, step: Step, headers: dict[str, str] | None = None) -> Any:
    """The JSON object of one registry request; None if the image is not there. Public addresses
    only, and no redirect to another host."""
    try:
        with net.time_limit(step.take(registry)), net_opener.public_only(same_host=True):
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
