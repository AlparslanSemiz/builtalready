"""What a failed request is: the errors of `net` and how a GitHub quota error is told apart.
The names are used through `net` as well."""

import dataclasses

REJECTED = (400, 422)  # HTTP statuses: the source did not accept the query (`NotApplicable`)
# The JSON is valid but not in the expected shape.
FORMAT_ERRORS = (KeyError, TypeError, AttributeError, ValueError)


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


class TooLargeError(Unavailable):
    """The answer is larger than the reader takes; a smaller question may work."""


class NotApplicable(Unavailable):
    """The source did not accept this query (HTTP 400 or 422, for example npm search text over 64
    characters): it counts as not applicable for this query; the question stays measurable."""


def is_quota(path: str, error: Unavailable) -> bool:
    """Whether the error is a quota error (from the HTTP status and message, `Http`). On every
    path: 429 and the secondary limit (403 with Retry-After or "secondary rate limit"). On
    search: 403 "rate limit" (the primary quota too)."""
    info, message = error.http, error.http.message.lower()
    if info.state == 429:
        return True
    secondary = "secondary rate limit" in message or "retry-after" in info.headers
    search = path.startswith("search/") and "rate limit" in message
    return info.state == 403 and (secondary or search)
