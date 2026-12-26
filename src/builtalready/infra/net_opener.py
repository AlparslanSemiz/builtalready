"""An HTTPS opener with a time limit for the whole request (`net.fetch_bytes` uses it).

It keeps urllib's default handlers (proxy, TLS verification with `ssl.create_default_context`) and
recomputes the remaining time of the request (`DEADLINE`) at every step: DNS lookup, each address
attempt, TLS handshake, sending and each socket read (status line, headers, body). So a server that
drips bytes or a stuck DNS lookup cannot hold the request.

- Redirects go only to HTTPS, and inside `public_only(same_host=True)` only to the same host. The
  time limit and TLS exist only on the HTTPS path, and there is no handler for another scheme.
- The opener installed with `urllib.request.install_opener` is not used, on purpose. The proxy
  comes only from `urllib.request.getproxies` (environment variables, and the system settings on
  macOS)."""

import contextlib
import functools
import http.client
import io
import ipaddress
import socket
import ssl
import threading
import time
import typing
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from concurrent.futures import Future
from typing import Any

DEADLINE = threading.local()  # end time of this thread's request (monotonic; the caller sets it)
PUBLIC = (
    threading.local()
)  # `only`: public addresses only; `same_host`: no other host on a redirect


@contextlib.contextmanager
def public_only(same_host: bool = False) -> Iterator[None]:
    """Requests of this thread (redirects too) connect only to addresses of the public internet.
    For links from READMEs: a name can resolve to a machine in the user's own network. With
    `same_host` a redirect to another host is an error (a registry request: its headers, such as
    a pull token, never travel to another host)."""
    previous = getattr(PUBLIC, "only", False), getattr(PUBLIC, "same_host", False)
    PUBLIC.only, PUBLIC.same_host = True, same_host
    try:
        yield
    finally:
        PUBLIC.only, PUBLIC.same_host = previous


NAT64 = ipaddress.IPv6Network("64:ff9b::/96")  # the last 32 bits are an IPv4 address


def _is_public(target: tuple[Any, ...]) -> bool:
    address = ipaddress.ip_address(str(target[0]).split("%", 1)[0])
    if address in NAT64:
        address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    old_private = isinstance(address, ipaddress.IPv6Address) and address.is_site_local
    return address.is_global and not address.is_multicast and not old_private


def _refuse_own_network(host: str, port: int) -> None:
    """Behind a proxy the proxy looks the name up, and it may know the names of the own network. So
    the name must resolve here too, to public addresses only."""
    if not all(_is_public(target) for *_, target in _resolve(host, port)):
        raise OSError("not a public address")


def _remaining() -> float:
    """Seconds left for the request; `TimeoutError` once it is over (an OSError, so it becomes
    `Unavailable`)."""
    remaining = getattr(DEADLINE, "value", 0.0) - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("timed out")
    return remaining


def _resolve(host: str, port: int) -> list[Any]:  # getaddrinfo records
    """DNS lookup limited by the remaining time. `getaddrinfo` has no timeout, so it runs in its
    own daemon thread; when time runs out `TimeoutError` is raised (a stuck lookup ends by
    itself)."""
    future: Future[list[Any]] = Future()

    def resolve() -> None:
        try:
            future.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError as error:
            future.set_exception(error)
        except UnicodeError:  # an empty label or one over 63 characters; the text is from outside
            future.set_exception(OSError("not a valid host name"))

    threading.Thread(target=resolve, daemon=True).start()
    return future.result(timeout=_remaining())


def _connect(
    address: tuple[str, int], _duration: float | None, source: tuple[str, int] | None = None
) -> socket.socket:
    """Like `socket.create_connection` (the signature `HTTPConnection` expects; the timeout it
    passes is ignored). Each address attempt is limited by the remaining time and stops when it
    runs out. The timeout of the connected socket is reset to the time left: the TLS handshake
    follows at once and must finish within it (CPython `_ssl`)."""
    last_error: OSError = OSError(f"could not resolve the address: {address[0]}")
    for family, kind, protocol, _, target in _resolve(*address):
        seconds = _remaining()
        if getattr(PUBLIC, "direct", False) and not _is_public(target):
            last_error = OSError("not a public address")
            continue
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(seconds)
            if source:
                sock.bind(source)
            sock.connect(target)
        except OSError as error:
            sock.close()
            last_error = error
            continue
        sock.settimeout(_remaining())
        return sock
    raise last_error


def _timed_reader(sock: Any) -> io.BufferedReader:  # a socket or an SSLSocket
    """The socket's own reader (the close count is its), with every `recv` limited by the
    remaining time of the request (headers and body). After a read the timeout is reset to the
    time left too, so the TLS handshake that follows the answer of a proxy tunnel does not start
    with the old timeout."""
    raw = sock.makefile("rb", buffering=0)
    original = raw.readinto

    def readinto(buffer: Any) -> int | None:  # a writable memory view
        sock.settimeout(_remaining())
        read = original(buffer)
        sock.settimeout(_remaining())
        return read

    raw.readinto = readinto
    return io.BufferedReader(raw)


class _TimedResponse(http.client.HTTPResponse):
    """An HTTP response whose status line, headers and body are read through `_timed_reader`."""

    def __init__(self, sock: Any, *args: Any, **kwargs: Any) -> None:
        super().__init__(sock, *args, **kwargs)
        self.fp.close()  # the socket's own reader (its close count drops; the socket stays open)
        self.fp = _timed_reader(sock)


class _TimedConnection(http.client.HTTPSConnection):
    """An HTTPS connection: DNS and address attempts go through `_connect`, the handshake and
    sending use the remaining time, and the response (also that of a proxy tunnel) is a
    `_TimedResponse`."""

    response_class = _TimedResponse

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        vars(self)["_create_connection"] = _connect  # `HTTPConnection.connect` connects with this

    def connect(self) -> None:
        # behind a proxy the connection goes to the proxy, which may be in the own network
        only, tunnel = getattr(PUBLIC, "only", False), getattr(self, "_tunnel_host", None)
        PUBLIC.direct = only and not tunnel
        if only and tunnel and not getattr(PUBLIC, "same_host", False):  # else a fixed registry
            _refuse_own_network(tunnel, getattr(self, "_tunnel_port", None) or 443)
        super().connect()
        self.sock.settimeout(_remaining())  # after the handshake: sending uses the time left


class _TimedHTTPS(urllib.request.HTTPSHandler):
    """An HTTPS handler that opens a `_TimedConnection`. TLS verification is the same as in
    `urlopen`."""

    def __init__(self) -> None:
        self.context = ssl.create_default_context()
        self.context.set_alpn_protocols(["http/1.1"])
        super().__init__(context=self.context)

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_TimedConnection, req, context=self.context)


class _Redirects(urllib.request.HTTPRedirectHandler):
    """urllib's redirects, refused to another host inside `public_only(same_host=True)`."""

    @typing.override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,  # the response
        code: int,
        msg: str,
        headers: Any,  # the response headers
        newurl: str,
    ) -> urllib.request.Request | None:
        here, there = (urllib.parse.urlsplit(url).hostname for url in (req.full_url, newurl))
        if getattr(PUBLIC, "same_host", False) and here != there:
            raise urllib.error.HTTPError(newurl, code, "redirect to another host", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# The defaults of `build_opener` without the http, ftp, file and data handlers: a redirect to
# another scheme fails in `UnknownHandler` (`URLError: unknown url type`).
HANDLERS = (
    urllib.request.ProxyHandler,
    urllib.request.UnknownHandler,
    urllib.request.HTTPDefaultErrorHandler,
    _Redirects,
    urllib.request.HTTPErrorProcessor,
    _TimedHTTPS,
)


class Opener:
    """An opener with a time limit. The handler chain is built on the first request: reading
    the system proxy settings on macOS starts a thread, which must not happen at import."""

    @functools.cached_property
    def director(self) -> urllib.request.OpenerDirector:
        """The handler chain built from `HANDLERS` (not an installed opener)."""
        director = urllib.request.OpenerDirector()
        for handler in HANDLERS:
            director.add_handler(handler())
        return director

    def open(self, request: urllib.request.Request, timeout: float) -> Any:  # an HTTP response
        """Like `OpenerDirector.open` (redirects, proxy and error handlers)."""
        return self.director.open(request, timeout=timeout)


OPENER = Opener()
