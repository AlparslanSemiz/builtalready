"""builtalready tests cannot reach the network: a real HTTPS call (`urlopen`, socket, DNS lookup),
a `gh` call or a Codex call fails the test with `pytest.fail`. A test that needs the network
installs its own fake, which replaces the one of this fixture.
Scan tests use a small fixed source list, not the real `sources.toml`; hub index tests use a
small index file (the `index` fixture)."""

import contextlib
import copy
import json
import os
import re
import socket
import sqlite3
import sys
import urllib.request
from collections.abc import Callable, Collection, Iterator
from pathlib import Path
from typing import Any, NoReturn

import pytest

from builtalready.builders import catalog_builder, hub_builder, hub_indexing
from builtalready.cli import find
from builtalready.core.texts.hub_text import Row
from builtalready.infra import errors, github_quota, net
from builtalready.infra.net import Unavailable
from builtalready.llm import claude_cli, codex_cli, gemini_cli, limits
from builtalready.search import channels
from builtalready.sources import own_registry, remote_search
from builtalready.sources.local import catalog as catalog_source
from builtalready.sources.local import hub_index
from builtalready.sources.registries import ecosystems, homebrew
from tests import recorded
from tests.fake_web import NOTHING, FakeWeb, empty

_BREW_INDEX = homebrew.brew_index  # `offline` replaces it; `web` puts it back


def _source(name: str, scan: str, area: str = "general") -> dict[str, Any]:
    url = f"https://github.com/example/{name}" if scan == "awesome" else f"https://{name}.example"
    return {
        "name": name,
        "url": url,
        "area": area,
        "purpose": name,
        "scanner": scan,
    }


SOURCES = {  # a small, fixed copy of the real sources: one general source for each scanner
    "sources": [
        *(
            _source(name, kind)
            for name, kind in (
                ("github-search", "github-search"),
                ("hn", "hn"),
                ("npm", "npm"),
                ("crates.io", "crates"),
                ("homebrew", "brew"),
                ("ossinsight-catalog", "catalog"),
                ("ecosyste.ms", "ecosystems"),
                ("deps.dev", "depsdev"),
                ("awesome", "awesome"),
            )
        ),
        _source("awesome-claude-code", "awesome", "dev")
        | {"url": "https://github.com/hesreallyhim/awesome-claude-code"},
    ],
    "tools": [
        {
            "name": "cc-safety-net",
            "url": "https://github.com/kenryu42/cc-safety-net",
            "status": "trial",
            "note": "Blocks destructive commands and secret reads",
        },
    ],
    "in_house": [],
}


def _forbidden(what: str) -> Callable[..., NoReturn]:
    def call(*_: object, **__: object) -> NoReturn:
        pytest.fail(f"test tried to reach the network ({what}); install a fake")

    return call


def _local_only(original: Callable[..., None]) -> Callable[..., None]:
    """The socket guard. On Windows `socket.socketpair` (asyncio's event loop) is a pair over
    loopback, so a connection to loopback passes there; everywhere else every connection fails."""

    def connect(self: socket.socket, address: Any) -> None:
        if sys.platform == "win32" and address[0] in ("127.0.0.1", "::1"):
            return original(self, address)
        return _forbidden("socket")()

    return connect


@pytest.fixture(autouse=True)
def offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """In every test the network, Codex and Claude are off, and GitHub calls go to HTTPS, not to
    the CLI. The user cache (model answers, the mark of a "full" family) is in a temporary
    directory and the in-process mark is empty. A `live` test keeps the network."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("BUILTALREADY_CONFIG", os.devnull)  # no configuration file of this machine
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no-config"))  # nor its private words
    # the install hint names the extras of this environment: in a test there are none
    monkeypatch.setattr(errors, "find_spec", lambda _module: None)
    if request.node.get_closest_marker("live"):
        return
    monkeypatch.setattr(limits, "FULL", {})
    # the search allowance is counted per process: each test starts with an unread one
    monkeypatch.setattr(github_quota, "SEARCH", github_quota.Quota())
    monkeypatch.setitem(ecosystems.QUOTA, "end", 0.0)
    monkeypatch.setitem(ecosystems.STORE, "dir", None)  # a test that starts the command sets it
    monkeypatch.setattr(urllib.request, "urlopen", _forbidden("https"))
    monkeypatch.setattr(net.OPENER, "open", _forbidden("https"))
    monkeypatch.setattr(socket.socket, "connect", _local_only(socket.socket.connect))
    monkeypatch.setattr(
        socket, "getaddrinfo", _forbidden("dns")
    )  # the name lookup before the connection too
    monkeypatch.setattr(net, "is_installed", lambda: False)  # GitHub calls go to HTTPS, not to `gh`
    monkeypatch.setattr(net, "gh", _forbidden("gh"))  # also when a test says `gh` is installed
    monkeypatch.setenv("BUILTALREADY_RELEVANCE", "0")  # a model call; it has its own tests
    monkeypatch.setattr(homebrew, "brew_index", lambda: ([], None))  # 50 MB; an empty index
    monkeypatch.setattr(codex_cli, "execute", _forbidden("codex"))
    monkeypatch.setattr(gemini_cli, "is_installed", lambda: False)  # not on every machine
    monkeypatch.setattr(gemini_cli, "execute", _forbidden("gemini"))
    monkeypatch.setattr(
        claude_cli, "execute", _forbidden("claude")
    )  # the Claude path of the judge and of the web search
    for name in (
        "BUILTALREADY_WEB",
        "BUILTALREADY_JUDGE_FAMILY",
        "BUILTALREADY_EXAM_WEB",
    ):  # off by default
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        find, "enable_speedups", lambda: None
    )  # persistent cache and allowance read: they have their own test


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeWeb]:
    """The public services answer through one fake at the HTTPS opener (`tests.fake_web`), the
    Homebrew index too; set `web.down` to make addresses fail, read `web.requests`."""
    fake = FakeWeb()
    monkeypatch.setattr(net.OPENER, "open", fake.open)
    monkeypatch.setattr(homebrew, "brew_index", _BREW_INDEX)
    homebrew._brew_index.cache_clear()  # read once per process: not one of an earlier test
    homebrew.FAILED.clear()
    yield fake
    homebrew._brew_index.cache_clear()


@pytest.fixture
def fixed_sources(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`own_registry.load` returns the small fixed list (`SOURCES`; a copy private to the test)."""
    data = copy.deepcopy(SOURCES)
    monkeypatch.setattr(own_registry, "load", lambda: data)
    return data


@pytest.fixture
def empty_network(
    web: FakeWeb, monkeypatch: pytest.MonkeyPatch, fixed_sources: dict[str, Any]
) -> dict[str, Any]:
    """A scan with the fixed sources (returned); GitHub and HTTPS answer empty, the Homebrew
    index is empty."""
    web.answer = empty
    monkeypatch.setattr(homebrew, "brew_index", lambda: ([], None))
    return fixed_sources


ROWS = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "caddyserver/caddy", "web server", "https", 60000, "apache-2.0", "Go", "2026-12-01", 0),
    (2, "baska/caddy", "copy", None, 50, "mit", "Go", "2026-01-01", 0),
    (3, "a/b_c", "with underscore", None, 10, "mit", "Go", "2026-01-01", 0),
    (4, "a/bxc", "similar name", None, 99999, "mit", "Go", "2026-01-01", 0),
    (5, "z/supercaddy", "similar name ending", None, 999999, "mit", "Go", "2026-01-01", 0),
]


@pytest.fixture
def with_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The model path is on (conftest turns it off); cache and catalog are in a temporary
    directory."""
    monkeypatch.delenv("BUILTALREADY_NO_MODEL")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    catalog = tmp_path / "catalog.db"
    catalog_builder.write(catalog, ROWS, {}, {"sources": catalog_source.ATTRIBUTION})
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog))
    return catalog


def source_row(section: str, name: str, address: str, description: str = "") -> Row:
    """A row of a hub index test (the section address is made from the section name)."""
    return Row(section, f"https://h.example#{section}", name, address, description)


_s = source_row
SHARED = [_s("Misc", f"t{i}", f"https://github.com/o/t{i}", "misc tool") for i in range(45)]
HUBS = {  # hub → rows; "copy" is a 100% copy of "list-a" (30 tools or more): counts as one
    "list-a": [*SHARED, _s("Backup", "restic", "https://github.com/restic/restic", "fast backup"),
                _s("Backup", "borg", "https://borgbackup.org", "dedup backup")],
    "copy": [*SHARED, _s("Backup", "restic", "https://github.com/restic/restic", "backup")],
    "list-b": [_s("Backup tools", "restic", "https://github.com/restic/restic", "backup"),
                _s("Backup tools", "kopia", "https://github.com/kopia/kopia", "backup sync"),
                _s("Backup tools", "borg", "https://www.borgbackup.org/", "backup")],
    "by_size": [*(_s("Everything", f"m{i}", f"https://m{i}.example", "misc") for i in range(96)),
              *(_s("Everything", f"y{i}", f"https://y{i}.example", "backup") for i in range(4))],
    "question": [Row("Need backup", "https://q.example/1", "Need backup", "https://q.example/1",
                   "backup question")],
    "fake": [Row("Backup", "https://baska.example/#b", "x", "https://baska.example/#b",
                    "backup")],
}  # fmt: skip
HUB_ADDRESS = {"question": "https://q.example", "fake": "https://h.example"}


@pytest.fixture
def index(tmp_path: Path) -> Path:
    """A small catalog (only restic) and a hub index file made with the builder."""
    catalog = tmp_path / "catalog.db"
    with contextlib.closing(sqlite3.connect(catalog)) as db:
        db.execute("CREATE TABLE repo(name TEXT, stars INT)")
        db.execute("INSERT INTO repo VALUES ('restic/restic', 30000)")
        db.commit()
    path = tmp_path / "index.db"
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        for hub, rows in HUBS.items():
            address = HUB_ADDRESS.get(hub, "https://h.example")
            hub_index.write(b, hub, hub_index.Hub(hub, address, "record", "CC-BY-SA-4.0"), rows)
        hub_indexing.index_hubs(b, catalog)
    return path


def fake_github(
    monkeypatch: pytest.MonkeyPatch,
    new_name: dict[str, str] | None = None,
    **state: Collection[str],
) -> list[str]:
    """A fake GitHub repository endpoint for the live check: `state["absent"]` gives 404,
    `state["error"]` gives 502, the other repositories have 10 stars (`state["archived"]`:
    archived; `new_name` maps old → new: a moved repository). Returns the repositories that
    were called."""
    call: list[str] = []

    def read(path: str, *_: object, **__: object) -> str:
        repo = path.removeprefix("repos/")
        call.append(repo)
        if path == "search/repositories":
            return json.dumps(NOTHING)
        if repo in state.get("absent", ()) or repo in state.get("error", ()):
            raise Unavailable(
                "github", None, net.Http(404 if repo in state.get("absent", ()) else 502)
            )
        name = (new_name or {}).get(repo, repo)
        archive = repo in state.get("archived", ())
        return json.dumps({"full_name": name, "stargazers_count": 10, "archived": archive})

    monkeypatch.setattr(remote_search, "read_github", read)
    return call


FRESH = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "t/one", "split pdf pages fast", None, 12, "mit", "Go", "2026-11-01", 0),
    (2, "t/two", "split pdf pages tool", None, 11, "mit", "Go", "2026-11-01", 0),
    (3, "t/three", "split pdf pages cli", None, 10, "mit", "Go", "2026-11-01", 0),
]


@pytest.fixture
def fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The fresh catalog file (`FRESH`: not in the frozen catalog). Returns the order of the
    channel for the query "split pdf" (small tool score)."""
    path = tmp_path / "fresh.db"
    catalog_builder.write(path, FRESH, {}, {"date": "2026-12-01"})
    monkeypatch.setenv("BUILTALREADY_FRESH_CATALOG", str(path))
    return [a["name"] for a in channels.channels("split pdf", {})["fresh"]]


ASKED_FOR = {  # marker: why it is skipped unless `-m <marker>` asks for it
    "smoke": "real model call: run with `-m smoke`",
    "live": "real registries: run with `-m live`",
}


def pytest_configure() -> None:
    """No test sees the data files or model CLIs of this machine; a test that wants them installs
    its own or a fake."""
    for name in ("CATALOG", "FRESH_CATALOG", "HUB_INDEX"):
        os.environ[f"BUILTALREADY_{name}"] = f"/var/empty/builtalready-no-{name.lower()}.db"
    os.environ["BUILTALREADY_NO_MODEL"] = "1"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """`smoke` and `live` tests are skipped unless `-m smoke` or `-m live` asks for them (whole
    marker names: `-m "not delivered"` asks for neither)."""
    words = re.findall(r"[\w-]+", config.getoption("markexpr") or "")
    for marker, reason in ASKED_FOR.items():
        if any(word == marker and words[i - 1 : i] != ["not"] for i, word in enumerate(words)):
            continue
        for item in items:
            if marker in item.keywords:
                item.add_marker(pytest.mark.skip(reason=reason))


@contextlib.contextmanager
def stops(capsys: pytest.CaptureFixture[str], message: str) -> Iterator[dict[str, str]]:
    """The block ends the run as a usage error: exit code 2 and the message on stderr. The
    yielded dictionary gets the whole standard error ("err") after the block."""
    captured: dict[str, str] = {}
    with pytest.raises(SystemExit) as exit_info:
        yield captured
    assert exit_info.value.code == 2
    captured["err"] = capsys.readouterr().err
    assert message in captured["err"]


@pytest.fixture
def recorded_network(monkeypatch: pytest.MonkeyPatch, fixed_sources: None) -> list[str]:
    """With the fixed sources, GitHub and HTTPS give the recorded answers (`tests/recorded.py`);
    returns the paths that were called."""
    calls: list[str] = []
    github, fetch = recorded.answers(calls)
    monkeypatch.setattr(remote_search, "github", github)
    monkeypatch.setattr(remote_search, "fetch", fetch)
    return calls
