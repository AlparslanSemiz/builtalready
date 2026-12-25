"""A connection that closes before the announced end of the body."""

import http.client
import socket
import time

import pytest

from builtalready.infra import net


def _response(body: bytes, length: int) -> http.client.HTTPResponse:
    ours, theirs = socket.socketpair()
    with theirs:
        theirs.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % length + body)
    with ours:
        response = http.client.HTTPResponse(ours)
        response.begin()
    return response


def test_a_body_shorter_than_announced_is_not_a_download():
    deadline = time.monotonic() + 5
    with _response(b"x" * 100, 100) as whole:
        assert net._timed_read(whole, 5000, deadline) == b"x" * 100
    with _response(b"x" * 100, 1000) as cut, pytest.raises(net.Unavailable, match="closed 900"):
        net._timed_read(cut, 5000, deadline)
    with _response(b"x" * 100, 100) as large:  # over the limit: the caller says so
        assert len(net._timed_read(large, 50, deadline)) == 51
