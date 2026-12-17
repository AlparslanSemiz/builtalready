"""Test infrastructure (`conftest`): a call that reaches the network, GitHub or Codex fails the
test, and a fixed source list replaces the real `sources.toml`."""

import socket
import urllib.request
from typing import Any

import pytest

from builtalready.infra import net
from builtalready.llm import codex_cli
from builtalready.search import pipeline


def test_network_github_and_codex_calls_fail_the_test(offline):
    assert offline is None  # set up by itself (autouse)
    execute: Any = codex_cli.execute  # its fake takes any arguments
    calls = (
        lambda: urllib.request.urlopen("https://example.com"),
        lambda: socket.create_connection(("example.com", 443), timeout=1),
        lambda: socket.getaddrinfo("example.com", 443),
        lambda: net.github("search/repositories", {"q": "x"}),
        lambda: execute(["codex", "exec"]),
    )
    for call in calls:
        with pytest.raises(pytest.fail.Exception, match="tried to reach the network"):
            call()


def test_empty_network_scans_with_the_fixed_sources(empty_network):
    assert pipeline.registry.load() is empty_network
    result = pipeline.scan("secret scanner")
    assert {"github-search", "hn", "awesome"} <= set(result["sources_checked"])
    assert result["candidates"] == []
