"""Keyless network reads: HTTPS GET and the GitHub REST API (through `gh` when it is installed).
Every failure becomes `Unavailable`; no value is made up. No shell is opened: `gh` is called
through `builtalready.infra.github_cli`, with a list of arguments."""

import contextlib
import dataclasses
import functools
import http.client
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any

from builtalready.core.parsing import well_formed
from builtalready.infra import github_quota
from builtalready.infra.github_cli import gh, is_installed
from builtalready.infra.net_opener import DEADLINE, OPENER

DEFAULT_TIMEOUT, BODY_MAX = 20, 2 * 1024 * 1024  # seconds; bytes (a larger response fails)
# Seconds per request in total (connect, headers and body; +1 s for each MB of the body limit).
# Every socket read is limited by the time left, so a server that drips bytes cannot hold the run.
REQUEST_TIMEOUT, CHUNK = 30, 64 * 1024
CONCURRENCY_MAX = 8  # most requests at once (GitHub's secondary limit punishes bursts)
CONCURRENCY = threading.BoundedSemaphore(CONCURRENCY_MAX)
USER_AGENT = "tool-search/1"  # neutral: carries no project or user name
HOLDER = threading.local()  # whether this thread holds a slot of `CONCURRENCY` (`in_turn`)
LIMIT = threading.local()  # seconds for the requests of this thread (`time_limit`)


@dataclasses.dataclass(frozen=True)
class Http:
    """The core of an HTTP error response: status code, quota headers (lower case) and a bounded
    body message (stderr on the `gh` path). Quota and rejection decisions read this, not text."""

    state: int | None = None
    headers: dict[str, str] = dataclasses.field(default_factory=dict)
    message: str = ""


class Unavailable(Exception):
    """The source could not be reached or its answer could not be parsed. `wait` is the server's
    Retry-After in seconds; `http` is the core of the HTTP error, if there was one (`Http`)."""

    def __init__(
        self, message: str, retry_after: float | None = None, core: Http | None = None
    ) -> None:
        super().__init__(message)
        self.wait, self.http = retry_after, core or Http()


class NotApplicable(Unavailable):
    """The source did not accept this query (HTTP 400 or 422, for example npm search text over 64
    characters): it counts as not applicable for this query; the question stays measurable."""


REJECTED = (400, 422)  # HTTP statuses: the source did not accept the query (`NotApplicable`)
QUOTA_HEADERS = ("retry-after", "x-ratelimit-remaining", "x-ratelimit-reset")
ERROR_BODY = 300  # bytes read from an HTTP error body (for the quota message)

# The JSON is valid but not in the expected shape.
FORMAT_ERRORS = (KeyError, TypeError, AttributeError, ValueError)


def fetch(
    url: str,
    headers: dict[str, str] | None = None,
    max_: int = BODY_MAX,
    permission: Callable[[], None] | None = None,
) -> str:
    """Keyless HTTPS GET; returns the body as text. Every error and a body over `max_` bytes is
    `Unavailable` (a large download, such as the Homebrew index, raises the limit on purpose).
    `permission` (the search quota) is called after the slot is taken, just before sending."""
    try:
        return fetch_bytes(url, headers, max_, permission).decode("utf-8")
    except UnicodeDecodeError as error:
        raise Unavailable("the response is not UTF-8") from error


def fetch_bytes(
    url: str,
    headers: dict[str, str] | None = None,
    max_: int = BODY_MAX,
    permission: Callable[[], None] | None = None,
) -> bytes:
    """`fetch` with the raw body (for example a compressed archive); same limits and errors."""
    if not url.startswith("https://"):
        raise Unavailable("https only")
    headers = {"User-Agent": USER_AGENT, **(headers or {})}
    request = urllib.request.Request(url, headers=headers)  # noqa: S310  # https only (checked above)
    try:
        with in_turn():  # the permission and the time limit start after the wait for a slot
            if permission:
                permission()
            seconds = getattr(LIMIT, "value", None) or REQUEST_TIMEOUT + max_ / (1 << 20)
            deadline = time.monotonic() + seconds
            DEADLINE.value = deadline
            with OPENER.open(request, timeout=min(DEFAULT_TIMEOUT, seconds)) as answer:
                body = _timed_read(answer, max_, deadline)
    except TimeoutError as error:
        raise Unavailable("timed out") from error
    except (OSError, ValueError, http.client.HTTPException) as error:  # including IncompleteRead
        raise _request_error(error) from error
    if len(body) > max_:
        raise Unavailable(f"the response exceeds {max_} bytes")
    return body


@contextlib.contextmanager
def time_limit(seconds: float) -> Iterator[None]:
    """The requests of this thread in the block take at most `seconds` each (a caller with a
    deadline), counted from the moment the request has its slot."""
    LIMIT.value = seconds
    try:
        yield
    finally:
        LIMIT.value = None


def _request_error(error: BaseException) -> Unavailable:
    """Turn a request error into `Unavailable` (HTTP 400 and 422: `NotApplicable`). An HTTP error
    carries its status, quota headers and the first `ERROR_BODY` bytes of its body (`Http`)."""
    if isinstance(getattr(error, "reason", None), TimeoutError):  # DNS or connect timeout
        return Unavailable("timed out")
    message = str(error)[:120] or type(error).__name__
    if not isinstance(error, urllib.error.HTTPError):
        return Unavailable(message)
    headers = {name.lower(): str(value) for name, value in (error.headers or {}).items()}
    try:
        body = error.read(ERROR_BODY).decode("utf-8", "replace")
    except (OSError, ValueError, http.client.HTTPException):
        body = ""
    quota = {name: headers[name] for name in QUOTA_HEADERS if name in headers}
    core = Http(error.code, quota, " ".join(f"{error.reason} {body}".split()))
    kind = NotApplicable if error.code in REJECTED else Unavailable
    return kind(message, _retry_after(error), core)


def _retry_after(error: BaseException) -> float | None:
    """The Retry-After header of an HTTP error in seconds; None if missing or not a number."""
    value = error.headers.get("Retry-After") if isinstance(error, urllib.error.HTTPError) else None
    return float(value) if value and str(value).strip().isdigit() else None


def _is_quota(path: str, error: Unavailable) -> bool:
    """Whether the error is a quota error (from the HTTP status and message, `Http`). On every
    path: 429 and the secondary limit (403 with Retry-After or "secondary rate limit"). On
    search: 403 "rate limit" (the primary quota too)."""
    info, message = error.http, error.http.message.lower()
    if info.state == 429:
        return True
    secondary = "secondary rate limit" in message or "retry-after" in info.headers
    search = path.startswith("search/") and "rate limit" in message
    return info.state == 403 and (secondary or search)


def _timed_read(answer: Any, max_: int, deadline: float) -> bytes:  # a readable HTTP response
    """Read the body in chunks (`read1`: one socket read, as much as has arrived), at most
    `max_` + 1 bytes. `Unavailable` if `deadline` (monotonic) passes or the connection closes
    before the announced length (`read1` does not raise IncompleteRead then)."""
    chunks, size = [], 0
    read = getattr(answer, "read1", answer.read)
    while size <= max_ and (chunk := read(min(CHUNK, max_ + 1 - size))):
        chunks.append(chunk)
        size += len(chunk)
        if time.monotonic() > deadline:
            raise Unavailable("timed out (while reading the body)")
    if size <= max_ and (left := getattr(answer, "length", None)):
        raise Unavailable(f"the connection closed {left} bytes before the end of the body")
    return b"".join(chunks)


def github(path: str, param: dict[str, str | int] | None = None, raw: bool = False) -> str:
    """GitHub REST GET: through `gh` if it is installed (logged in, higher rate limit), else
    keyless. A search call takes a unit of the search quota first (`github_quota.take_slot`), so
    concurrent calls take turns. If the quota is exceeded anyway (another process may use the
    same identity; 429 and the secondary limit on every path), it tries once more: a search call
    after the window has renewed (`_window_known`), any other after Retry-After (at most
    `QUOTA_CAP`) or `QUOTA_WAIT`. A quota wait beyond the budget of the
    run (`github_quota.limited_waits`) is `Unavailable` at once."""
    try:
        return _with_retry(path, param or {}, raw)
    except github_quota.UsedUp as error:
        raise Unavailable(str(error)) from error


def _with_retry(path: str, param: dict[str, str | int], raw: bool) -> str:
    try:
        return _github(path, param, raw)
    except Unavailable as error:
        if not _is_quota(path, error):
            raise
        if (answer := _after_reset(path, param, raw, error)) is not None:
            return answer
        seconds = github_quota.QUOTA_WAIT if error.wait is None else error.wait
    seconds = min(github_quota.QUOTA_CAP, seconds)
    github_quota.wait_for_quota(seconds)  # first: a refused wait leaves the known reset time
    with github_quota.SEARCH_LOCK:
        github_quota.SEARCH.reset = 0.0  # the server disagreed: read the quota again
    return _github(path, param, raw)


def _after_reset(
    path: str, param: dict[str, str | int], raw: bool, error: Unavailable
) -> str | None:
    """The second try of a search call whose reset time is known (`take_slot` waits for it, once
    for all threads); None if it is not known, or if the server refuses again."""
    if not _window_known(path, error):
        return None
    try:
        return _github(path, param, raw)
    except Unavailable as again:  # refused although calls seemed to be left
        if not _is_quota(path, again):
            raise
        return None


def _window_known(path: str, error: Unavailable) -> bool:
    """After a search call that found the quota (not the secondary limit) used up by another
    process: read the quota again, and tell whether its reset time is known. `gh` passes on no
    headers, so the error itself does not say when the window renews. The slot comes before the
    lock, as in `_github`: the other way round, threads that hold every slot and wait for the
    lock would block the read for good."""
    if not path.startswith("search/") or error.wait is not None:
        return False
    if "secondary" in error.http.message.lower():
        return False
    with in_turn(), github_quota.SEARCH_LOCK:
        if github_quota.SEARCH.remaining != 0 or time.time() >= github_quota.SEARCH.reset:
            _read_quota()  # else another thread of this run has just read it
        return github_quota.SEARCH.remaining is not None


def _read_quota() -> None:
    """Read the search quota from the server (`rate_limit` does not count against it). If that
    fails, the quota is unknown for a minute: after an answer in the wrong shape calls wait
    `SEARCH_INTERVAL` apart; after a network or server error they do not wait (the searches
    will probably fail too)."""
    search = github_quota.SEARCH
    try:
        found = read_json(_github("rate_limit", {}, False))["resources"]["search"]
        search.remaining, search.reset = int(found["remaining"]), float(found["reset"])
        search.unreachable = False
    except Unavailable:
        search.remaining, search.reset, search.unreachable = None, time.time() + 60, True
    except FORMAT_ERRORS:
        search.remaining, search.reset, search.unreachable = None, time.time() + 60, False


@contextlib.contextmanager
def in_turn() -> Iterator[None]:
    """Take a slot of `CONCURRENCY`. A thread that already holds one does not take another, so
    the quota read inside `permission` cannot deadlock."""
    if getattr(HOLDER, "held", False):
        yield
        return
    with CONCURRENCY:
        HOLDER.held = True
        try:
            yield
        finally:
            HOLDER.held = False


def _github(path: str, param: dict[str, str | int], raw: bool) -> str:
    """One GitHub request. The search quota unit (`github_quota.take_slot`) is taken just before
    sending (if the window renews while waiting, an old permission must not cause a double
    send)."""
    slot = functools.partial(github_quota.take_slot, _read_quota)
    permission = slot if path.startswith("search/") else None
    accepted = "application/vnd.github.raw" if raw else "application/vnd.github+json"
    if is_installed():
        args = ["api", "-X", "GET", path, "-H", f"Accept: {accepted}"]
        for name, value in param.items():
            args += ["-f", f"{name}={value}"]
        return _gh_api(args, permission)
    query = f"?{urllib.parse.urlencode(param)}" if param else ""
    return fetch(
        f"https://api.github.com/{path}{query}", {"Accept": accepted}, permission=permission
    )


def _gh_api(args: list[str], permission: Callable[[], None] | None) -> str:
    """Call `gh api`. An error becomes `Unavailable` (an HTTP 400 or 422 reported by gh becomes
    `NotApplicable`); the HTTP status is read from stderr (`Http`)."""
    try:
        with in_turn():
            if permission:
                permission()
            return gh(*args, timeout=DEFAULT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        reason = _gh_reason(error)
        codes = re.findall(r"\bHTTP (\d{3})\b", reason)
        state = int(codes[-1]) if codes else None  # the last one
        kind = NotApplicable if state in REJECTED else Unavailable
        core = Http(state, {}, reason[:ERROR_BODY])
        raise kind(f"{reason} (gh api {args[3]})"[:160], None, core) from error  # reason first


def _gh_reason(error: BaseException) -> str:
    """Why `gh` failed, without the command line: the timeout, gh's stderr or the message."""
    if isinstance(error, subprocess.TimeoutExpired):
        return f"timeout ({DEFAULT_TIMEOUT} s)"
    return " ".join(str(getattr(error, "stderr", "") or error).split())


SURROGATE = re.compile(r"\\u[dD][89a-fA-F]")


def read_json(text: str, kind: type = dict) -> Any:  # the caller checks the shape of the body
    """Parse a JSON answer that must be a `kind` (object or list). An answer that cannot be
    parsed or has another type is `Unavailable`."""
    try:
        data = json.loads(text)
        if SURROGATE.search(text):  # a lone one cannot be written as UTF-8 later
            data = json.loads(well_formed(json.dumps(data, ensure_ascii=False)))
    except (ValueError, RecursionError) as error:  # deep nesting too (one source drops)
        raise Unavailable("could not parse the JSON") from error
    if not isinstance(data, kind):
        raise Unavailable("unexpected response format")
    return data
