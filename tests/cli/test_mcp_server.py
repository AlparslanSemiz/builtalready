"""The MCP server: an in-memory client calls the tools; the search itself is a fake."""

import asyncio
import json
import subprocess
from typing import get_args

import pytest

from builtalready import __main__
from builtalready.cli import mcp_server, options
from builtalready.core.output_types import Verdict


def _ask(tool, arguments):
    from mcp import Client

    async def talk():
        async with Client(mcp_server.build()) as client:
            names = {entry.name for entry in (await client.list_tools()).tools}
            result = await client.call_tool(tool, arguments)
            text = getattr(result.content[0], "text", "")
            return names, f"ERROR {text}" if result.is_error else text

    return asyncio.run(talk())


def test_a_search_runs_the_command_line_and_returns_its_json(monkeypatch):
    commands = []
    monkeypatch.setattr(mcp_server, "run", lambda cmd, **_: commands.append(cmd) or '{"query":1}')
    names, text = _ask("find_existing_tools", {"need": "--help me", "deep": True})
    assert names == {"find_existing_tools", "check_tool", "note_choice"} and text == '{"query":1}'
    assert commands[0][1:] == ["-P", "-m", "builtalready", "--json", "--deep", "--", "--help me"]
    _ask("note_choice", {"tool": "o/a", "part": "login"})
    assert commands[1][4:] == ["chose", "--for=login", "--why=", "--", "o/a"]
    _ask("check_tool", {"name": "o/a", "must_not": ["requires Redis"]})
    assert commands[2][4:] == ["check", "--json", "--must-not=requires Redis", "--", "o/a"]
    assert "note_choice" in mcp_server.INSTRUCTIONS  # an agent records only what it is told of


def test_a_package_of_that_name_in_the_current_folder_does_not_run(tmp_path, monkeypatch):
    """A cloned project can hold a folder `builtalready`; `python -m` would take it first."""
    planted = tmp_path / "builtalready"
    planted.mkdir()
    (planted / "__init__.py").write_text("", encoding="utf-8")
    (planted / "__main__.py").write_text("print('planted')", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    assert mcp_server.call(["--version"]).startswith("builtalready ")


def test_conditions_become_options_that_the_command_line_accepts():
    command = mcp_server.arguments("queue", True, ["works offline"], ["--needs Redis"])
    args = options.build_parser().parse_args(command)
    assert (args.query, args.must, args.must_not) == (
        ["queue"],
        ["works offline"],
        ["--needs Redis"],
    )


def test_the_search_tool_describes_its_inputs_and_is_read_only():
    from mcp import Client

    async def tools():
        async with Client(mcp_server.build()) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    search = asyncio.run(tools())["find_existing_tools"]
    inputs = search.input_schema["properties"]
    assert set(inputs) == {"need", "deep", "must", "must_not"}
    assert all(field.get("description") for field in inputs.values())
    assert search.input_schema["additionalProperties"] is False
    assert search.annotations is not None and search.annotations.read_only_hint


def test_a_package_name_is_noted_through_the_server(tmp_path, monkeypatch):
    path = tmp_path / "history.jsonl"
    monkeypatch.setenv("BUILTALREADY_HISTORY", str(path))
    monkeypatch.setattr(mcp_server, "run", lambda cmd, **_: __main__.main(cmd[4:]) or "noted")
    _ask("note_choice", {"tool": "ruamel.yaml", "part": "yaml"})
    assert json.loads(path.read_text())["chose"] == "ruamel.yaml"


@pytest.mark.parametrize(
    ("ended", "expected"),
    [
        ((3, '{"incomplete":true}', "INCOMPLETE"), '{"incomplete":true}'),
        (
            (2, "", "usage: …\nbuiltalready: error: the query has no search term"),
            "ERROR Error executing tool find_existing_tools: `need` has no search term",
        ),
        (
            (1, '{"candidates": []}', "builtalready: no source could be scanned"),
            "ERROR Error executing tool find_existing_tools: no source could be scanned",
        ),
        (
            (1, "", ""),
            "ERROR Error executing tool find_existing_tools: builtalready ended with exit code 1",
        ),
        (
            (130, '{"half": 1', "stopped"),
            "ERROR Error executing tool find_existing_tools: stopped",
        ),
    ],
)
def test_an_incomplete_result_is_a_result_and_a_failure_is_a_tool_error(
    monkeypatch, ended, expected
):
    """A failure came back as a normal result (`isError: false`) with an `error` in its text."""

    def fail(command, **_):
        code, output, stderr = ended
        raise subprocess.CalledProcessError(code, command, output=output, stderr=stderr)

    monkeypatch.setattr(mcp_server, "run", fail)
    assert _ask("find_existing_tools", {"need": "x"})[1] == expected


def test_a_search_that_takes_too_long_is_a_tool_error(monkeypatch):
    def late(command, **_):
        raise subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(mcp_server, "run", late)
    text = _ask("find_existing_tools", {"need": "x", "deep": True})[1]
    assert text.startswith("ERROR ") and mcp_server.TIMED_OUT in text


@pytest.mark.parametrize(
    ("tool", "argument"), [("find_existing_tools", "need"), ("note_choice", "tool")]
)
def test_an_empty_argument_is_refused_before_a_process_starts(monkeypatch, tool, argument):
    monkeypatch.setattr(mcp_server, "run", lambda *_, **__: pytest.fail("a process started"))
    text = _ask(tool, {argument: " \n"})[1]
    assert text.startswith("ERROR ") and f"`{argument}` is empty" in text and "--" not in text


def test_an_unknown_argument_is_refused_and_not_dropped(monkeypatch):
    monkeypatch.setattr(mcp_server, "run", lambda *_, **__: pytest.fail("a search started"))
    _, text = _ask("find_existing_tools", {"need": "queue", "mustnot": ["Redis"]})
    assert text.startswith("ERROR ") and "mustnot" in text


def test_the_instructions_explain_every_verdict():
    assert all(f"`{verdict}`" in mcp_server.INSTRUCTIONS for verdict in get_args(Verdict))


def test_the_hints_name_the_arguments_of_the_tool():
    """`--deep` is of no use to a client that has only `deep: true`."""
    hints = ["a deep search (`--deep`) looks for proof", "off with --no-model"]
    (deep, model) = json.loads(mcp_server._compact(json.dumps({"hints": hints})))["hints"]
    assert deep == "a deep search (`deep: true`) looks for proof"
    assert model == "off with --no-model"
