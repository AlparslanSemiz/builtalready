"""Pages that a README links to are read from public addresses only (no network)."""

import socket
import time

import pytest

from builtalready.infra import net_opener


@pytest.fixture
def tried(monkeypatch):
    """The addresses that a connection tries; every attempt is refused."""
    addresses = []

    class Socket:
        def __init__(self, *_):
            pass

        def settimeout(self, _seconds):
            pass

        def connect(self, target):
            addresses.append(target[0])
            raise ConnectionRefusedError("refused")

        def close(self):
            pass

    monkeypatch.setattr(net_opener.socket, "socket", Socket)
    monkeypatch.setattr(net_opener.DEADLINE, "value", time.monotonic() + 5, raising=False)
    return addresses


def _connect(monkeypatch, *found):
    records = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in found]
    monkeypatch.setattr(net_opener, "_resolve", lambda *_: records)
    connection = net_opener._TimedConnection("name.example")
    with pytest.raises(OSError) as error:
        connection.connect()
    return str(error.value)


def test_a_name_that_resolves_to_the_own_network_is_not_contacted(tried, monkeypatch):
    private = ("10.0.0.1", "192.168.1.1", "127.0.0.1", "169.254.169.254", "::1", "fd00::1")
    old = ("fec0::1", "ff02::1", "224.0.0.1")  # site-local and multicast
    with net_opener.public_only():
        assert _connect(monkeypatch, *private, *old) == "not a public address" and tried == []
        _connect(monkeypatch, "10.0.0.1", "93.184.216.34")
        assert tried == ["93.184.216.34"]
        _connect(monkeypatch, "64:ff9b::a00:1")  # 10.0.0.1 written as a NAT64 address
        assert tried == ["93.184.216.34"]
    _connect(monkeypatch, "10.0.0.1")  # other requests: addresses that we chose ourselves
    assert tried.pop() == "10.0.0.1"


def test_behind_a_proxy_only_the_proxy_may_be_in_the_own_network(tried, monkeypatch):
    names = {"page.example": "93.184.216.34", "wiki.corp.example": "10.0.0.9"}

    def resolve(host, port):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (names.get(host, "10.0.0.1"), port))]

    monkeypatch.setattr(net_opener, "_resolve", resolve)
    for page, reached in (("page.example", ["10.0.0.1"]), ("wiki.corp.example", [])):
        connection = net_opener._TimedConnection("proxy.example")
        connection.set_tunnel(page)
        with net_opener.public_only(), pytest.raises(OSError, match=r"refused|not a public"):
            connection.connect()
        assert tried == reached
        tried.clear()


@pytest.mark.parametrize("host", ["www..example.com", "a" * 64 + ".example"])
def test_a_host_name_that_cannot_exist_fails_at_once(monkeypatch, host):
    """`getaddrinfo` raises `UnicodeError` for it, before any lookup."""
    monkeypatch.setattr(socket, "getaddrinfo", lambda name, *_, **__: name.encode("idna"))
    monkeypatch.setattr(net_opener.DEADLINE, "value", time.monotonic() + 0.5, raising=False)
    with pytest.raises(OSError, match="not a valid host name"):
        net_opener._resolve(host, 443)
