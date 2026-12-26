"""How the model CLIs are started and how their failures read (no real CLI)."""

import json
import threading
from pathlib import Path

import pytest

from builtalready.infra import process
from builtalready.infra.process_tree import UnsafeArgument
from builtalready.llm import calls, claude_cli, codex_cli, expansion, gemini_cli
from tests.llm.helpers import SENTENCE
from tests.platforms import CHILD_ENV


@pytest.fixture
def claude_fails(monkeypatch):
    """When Codex fails Claude is next and fails too (no real CLI); returns the environments."""
    envs = []
    monkeypatch.setattr(claude_cli, "execute", lambda _k, o: envs.append(o) or (1, "", "none"))
    return envs


def test_real_path_runs_codex_read_only(with_model, claude_fails, monkeypatch):
    commands = []

    def execute(command, env):
        commands.append((command, env))
        raise FileNotFoundError("codex")

    monkeypatch.setattr(codex_cli, "execute", execute)
    with pytest.raises(expansion.ModelUnavailable, match="codex did not run"):
        expansion.suggest(SENTENCE)
    command, env = commands[0]
    assert command[:4] == ["codex", "exec", "-s", "read-only"] and "--ephemeral" in command
    assert env.given == expansion.PROMPT + SENTENCE and env.timeout == expansion.DEFAULT_TIMEOUT
    assert set(env.variables) <= CHILD_ENV
    assert [o.given for o in claude_fails] == [expansion.PROMPT + SENTENCE]  # once to Claude


def test_codex_runs_directly_without_tools_and_hides_raw_stderr(
    with_model, claude_fails, monkeypatch
):
    commands = []

    def execute(command, env):
        commands.append(command)
        return 3, "", "auth failed TOKEN=secret-value-123"

    monkeypatch.setattr(codex_cli, "execute", execute)
    with pytest.raises(expansion.ModelUnavailable) as error:
        expansion.suggest(SENTENCE)
    assert commands[0][0] == "codex"
    assert str(error.value) == "codex: codex 3; claude: claude 1"  # no raw stderr
    assert "secret" not in str(error.value) and len(claude_fails) == 1
    for flag in ("--ignore-user-config", "web_search=disabled", "features.shell_tool=false"):
        assert flag in commands[0]


def _stream(kind):
    return json.dumps({"type": "item.completed", "item": {"type": kind}})


@pytest.mark.parametrize(
    ("kinds", "flags", "dropped"),
    [
        (("reasoning", "agent_message"), (), False),
        (("agent_message", "mcp_tool_call"), (), True),
        (("a_kind_of_tomorrow",), (), True),
        (("web_search",), (), True),
        (("web_search",), (codex_cli.WEB_SEARCH,), False),
        (("web_search", "mcp_tool_call"), (codex_cli.WEB_SEARCH,), True),
    ],
)
def test_an_answer_is_dropped_if_codex_used_a_tool(monkeypatch, kinds, flags, dropped):
    def execute(command, env):
        Path(command[command.index("-o") + 1]).write_text("{}", encoding="utf-8")
        return 0, "\n".join(map(_stream, kinds)), ""

    monkeypatch.setattr(codex_cli, "execute", execute)
    runner = codex_cli.CodexRunner("codex", {}, lambda _: [], {}, [], parent_flags=flags)
    assert runner.ask("question") == (None if dropped else {})
    assert ("called a tool" in runner.measurement[0].get("error", "")) is dropped


def test_invalid_utf8_output_means_no_model(with_model, claude_fails, monkeypatch):
    def execute(command, env):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")

    monkeypatch.setattr(codex_cli, "execute", execute)
    with pytest.raises(expansion.ModelUnavailable, match="cannot read the output"):
        expansion.suggest(SENTENCE)
    assert len(claude_fails) == 1


@pytest.mark.parametrize(
    ("refusal", "reason"),
    [
        (None, "claude: claude is not installed"),
        (UnsafeArgument("claude.cmd: arguments"), "claude: claude is a .cmd file that Windows "
         "cannot call safely (install the .exe build)"),
    ],
)  # fmt: skip
def test_a_claude_that_cannot_start_is_a_failed_call_with_a_fixed_reason(
    with_model, monkeypatch, refusal, reason
):
    """Codex fails, Claude is not installed (an empty PATH, the real start) or is a refused npm
    batch file on Windows: the search goes on and the reason says what to do, in fixed words."""
    monkeypatch.setattr(codex_cli, "execute", lambda _c, _e: (1, "", "codex broke"))
    monkeypatch.setattr(claude_cli, "execute", process.execute)
    monkeypatch.setenv("PATH", str(Path(__file__).parent / "no-such-folder"))
    if refusal is not None:

        def refuse(_command):
            raise refusal

        monkeypatch.setattr(process.process_tree, "program", refuse)
    with pytest.raises(expansion.ModelUnavailable) as caught:
        expansion.suggest(SENTENCE)
    assert str(caught.value).endswith(reason) and "arguments" not in str(caught.value)


def test_a_cancelled_call_is_not_a_failure_that_falls_back(monkeypatch):
    """Ctrl-C or a set token: the start is refused with `ShuttingDown`, which no adapter turns
    into a failed call (routing would ask the next family)."""
    for adapter in (claude_cli, codex_cli, gemini_cli):
        monkeypatch.setattr(adapter, "execute", process.execute)
    token = threading.Event()
    token.set()
    with process.cancellable(token):
        for ask in (
            lambda: calls.ask_claude("x"),
            lambda: calls.ask_codex("x"),
            lambda: gemini_cli.ask("x", {}, 5),
        ):
            with pytest.raises(process.ShuttingDown):
                ask()
