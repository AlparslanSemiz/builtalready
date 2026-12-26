"""`infra.net`: https only, a total time limit, broken bodies, lone surrogates, the quota wait and
the error messages of `gh`."""

import email.message
import json
import subprocess
import time
import urllib.error

import pytest

from builtalready.infra import github_quota, net
from builtalready.infra.net import Unavailable


def _quota_network(monkeypatch, error):
    call, sleep = [], []

    def fetch(url, headers=None, permission=None):
        call.append(url)
        if len(call) == 1:
            raise error
        return "{}"

    monkeypatch.setattr(net, "is_installed", lambda: False)
    monkeypatch.setattr(net, "fetch", fetch)
    monkeypatch.setattr(net.time, "sleep", sleep.append)
    return call, sleep


def test_only_https():
    with pytest.raises(net.Unavailable):
        net.fetch("file:///etc/passwd")


def test_interrupted_http_body_unavailable(monkeypatch):
    import http.client

    class Interrupted:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, *_):
            raise http.client.IncompleteRead(b"{", 10)

    monkeypatch.setattr(net.OPENER, "open", lambda *a, **k: Interrupted())
    with pytest.raises(net.Unavailable):
        net.fetch("https://hn.algolia.com/api/v1/search")


def test_a_lone_surrogate_in_json_is_replaced():
    r"""JSON can carry "\ud800", UTF-8 cannot: the text went on into prompts and files."""
    assert net.read_json(r'{"a": "x\ud800y", "b": "\ud83d\ude00"}') == {
        "a": "x?y",
        "b": "\U0001f600",
    }


def test_a_host_that_drips_bytes_is_cut_by_the_total_request_time(monkeypatch):
    """The socket timeout covers one read; a body that sends one byte every 50 ms is cut by the
    total time (measured: a 90 s drip kept a run for 150 s)."""

    class Drip:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, _n):
            time.sleep(0.05)
            return b"x"

    monkeypatch.setattr(net, "REQUEST_TIMEOUT", 0.3)
    monkeypatch.setattr(net.OPENER, "open", lambda *_a, **_k: Drip())
    head = time.monotonic()
    with pytest.raises(Unavailable, match="timed out"):
        net.fetch("https://hn.algolia.com/api/v1/search", size_max=1024)
    assert time.monotonic() - head < 2.5


def test_429_waits_the_retry_after_time_and_warns_on_stderr_before_waiting(monkeypatch, capsys):
    call, sleep = _quota_network(
        monkeypatch, Unavailable("HTTP Error 429: Too Many Requests", 7, net.Http(429))
    )
    assert net.github("repos/o/r") == "{}" and len(call) == 2 and sleep == [7]
    assert "search limit, waiting 7 s" in capsys.readouterr().err


def test_secondary_quota_is_retried_and_retry_after_is_capped(monkeypatch):
    message = "You have exceeded a secondary rate limit"
    error = Unavailable(f"HTTP Error 403: {message}", 600, net.Http(403, {}, message))
    _, sleep = _quota_network(monkeypatch, error)
    assert net.github("repos/o/r/readme", raw=True) == "{}" and sleep == [github_quota.QUOTA_CAP]
    _, sleep = _quota_network(
        monkeypatch, Unavailable("HTTP Error 404: Not Found", None, net.Http(404))
    )
    with pytest.raises(Unavailable):
        net.github("repos/o/r")
    assert sleep == []


def test_retry_after_is_read_from_the_header_of_the_http_error(monkeypatch):
    headers = email.message.Message()
    headers["Retry-After"] = "12"
    error = urllib.error.HTTPError("https://x.invalid", 429, "Too Many", headers, None)

    def quota(*_a, **_k):
        raise error

    monkeypatch.setattr(net.OPENER, "open", quota)
    with pytest.raises(Unavailable) as caught:
        net.fetch("https://api.github.com/repos/o/r")
    assert caught.value.wait == 12.0 and net._retry_after(OSError("x")) is None


def test_gh_error_message_starts_with_the_reason(monkeypatch):
    def timeout(*_a, **_k):
        raise subprocess.TimeoutExpired(["gh", "api", "-X", "GET", "x" * 300], 20)

    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(net, "gh", timeout)
    with pytest.raises(Unavailable) as error:
        net.github("repos/o/r")
    assert str(error.value).startswith(f"timeout ({net.DEFAULT_TIMEOUT} s) (gh api repos/o/r)")


@pytest.mark.parametrize(("code", "rejected"), [(400, True), (422, True), (404, False)])
def test_only_a_refused_query_is_not_applicable(monkeypatch, code, rejected):
    """HTTP 400 and 422 say "not this query": the source is not counted as failed."""

    def refuse(request, **_kw):
        raise urllib.error.HTTPError(request.full_url, code, "no", email.message.Message(), None)

    monkeypatch.setattr(net.OPENER, "open", refuse)
    with pytest.raises(Unavailable) as error:
        net.fetch("https://registry.npmjs.org/-/v1/search")
    assert isinstance(error.value, net.NotApplicable) is rejected


def _search_quota(remaining: int) -> str:
    return json.dumps({"resources": {"search": {"remaining": remaining, "reset": time.time() + 9}}})


def test_a_refused_search_reads_the_quota_again_and_waits_for_the_window(monkeypatch):
    """Another process on the same login took the calls that this run still counted on."""
    asked, sleep = [], []
    left = iter([5, 0, 30])

    def fetch(url, headers=None, permission=None):
        if permission:
            permission()
        asked.append(url.rsplit("/", 1)[-1].split("?")[0])
        if asked[-1] == "rate_limit":
            return _search_quota(next(left))
        if asked.count("repositories") == 1:
            message = "API rate limit exceeded"
            raise Unavailable(message, None, net.Http(403, {}, message))
        return "{}"

    monkeypatch.setattr(net, "fetch", fetch)
    monkeypatch.setattr(net.time, "sleep", sleep.append)
    assert net.github("search/repositories", {"q": "x"}) == "{}"
    assert asked == ["rate_limit", "repositories", "rate_limit", "rate_limit", "repositories"]
    assert len(sleep) == 1 and 5 < sleep[0] <= 11


def test_searches_are_not_spaced_out_when_the_quota_cannot_be_reached(monkeypatch):
    """Without a network the searches fail anyway: waiting between them would only be slow."""
    sleep = []

    def fetch(url, headers=None, permission=None):
        if permission:
            permission()
        raise Unavailable("HTTP Error 502: Bad Gateway", None, net.Http(502))

    monkeypatch.setattr(net, "fetch", fetch)
    monkeypatch.setattr(net.time, "sleep", sleep.append)
    for _ in range(3):
        with pytest.raises(Unavailable):
            net.github("search/repositories", {"q": "x"})
    assert sleep == []


def test_an_http_error_keeps_its_quota_headers(monkeypatch):
    """`ecosystems` reads the reset time of a used-up quota from them."""
    headers = email.message.Message()
    headers["X-RateLimit-Reset"] = "123"
    headers["Set-Cookie"] = "x"

    def refuse(request, **_kw):
        raise urllib.error.HTTPError(request.full_url, 429, "no", headers, None)

    monkeypatch.setattr(net.OPENER, "open", refuse)
    with pytest.raises(Unavailable) as error:
        net.fetch("https://packages.ecosyste.ms/api/v1/packages/lookup")
    assert error.value.http.headers == {"x-ratelimit-reset": "123"}


def test_another_error_after_the_window_renewed_is_not_retried_again(monkeypatch):
    searches = []

    def fetch(url, headers=None, permission=None):
        if url.endswith("rate_limit"):
            return _search_quota(5)
        searches.append(url)
        if len(searches) == 1:
            message = "API rate limit exceeded"
            raise Unavailable(message, None, net.Http(403, {}, message))
        raise Unavailable("HTTP Error 502: Bad Gateway", None, net.Http(502))

    monkeypatch.setattr(net, "fetch", fetch)
    with pytest.raises(Unavailable, match="502"):
        net.github("search/repositories", {"q": "x"})
    assert len(searches) == 2


def test_the_last_status_of_gh_counts(monkeypatch):
    """`gh` may first name a redirect or an earlier attempt."""

    def gh(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, ["gh"], stderr="gh: HTTP 301, then HTTP 404")

    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(net, "gh", gh)
    with pytest.raises(Unavailable) as error:
        net.github("repos/o/r")
    assert error.value.http.state == 404
