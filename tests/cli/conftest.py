"""The command in a child process, for the tests of what a user sees."""

import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).parents[2]
# Python imports `sitecustomize` at start, before the command: it installs the fake network.
SITE = """
import socket

from builtalready.infra import github_cli, net
from tests.fake_web import FakeWeb


def refused(*_args, **_kwargs):
    raise SystemExit("the child process tried to reach the network")


socket.socket.connect = socket.getaddrinfo = refused
net.is_installed = github_cli.is_installed = lambda: False  # no `gh`
net.OPENER.open = FakeWeb(down={down!r}).open
"""

Command = Callable[..., subprocess.CompletedProcess[str]]


@pytest.fixture(autouse=True)
def _ctrl_c_works_after_the_test() -> Iterator[None]:
    """A command that was interrupted ignores further Ctrl-C until it ends. In a test it runs in the
    process of pytest, whose children would inherit that and could not be interrupted."""
    before = signal.getsignal(signal.SIGINT)
    yield
    signal.signal(signal.SIGINT, before)


@pytest.fixture
def command(tmp_path: Path) -> Command:
    """Run the command in a child that has no file, setting or network of this machine; its data
    files are those of `tmp_path / "home"`, `down` names pieces of addresses that answer 502."""

    def run(*args: str, down: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
        (tmp_path / "sitecustomize.py").write_text(SITE.format(down=down), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BUILTALREADY_", "XDG_"))}
        env |= {
            "PYTHONPATH": os.pathsep.join(
                [str(tmp_path), str(REPOSITORY), *filter(None, [env.get("PYTHONPATH")])]
            ),
            "PYTHONUTF8": "1",
            "BUILTALREADY_HOME": str(tmp_path / "home"),
            "BUILTALREADY_CONFIG": os.devnull,
            "BUILTALREADY_NO_MODEL": "1",
        }
        return subprocess.run(
            [sys.executable, "-m", "builtalready", *args],
            capture_output=True,
            encoding="utf-8",
            cwd=tmp_path,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )

    return run
