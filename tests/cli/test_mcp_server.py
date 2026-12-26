"""The MCP server: an in-memory client calls the tools; the search itself is a fake."""

import asyncio
import json
import subprocess

import pytest

from builtalready import __main__
from builtalready.cli import mcp_server


def _ask(tool, arguments):
    from mcp import Client

    async def talk():
        async with Client(mcp_server.build()) as client:
            names = {entry.name for entry in (await client.list_tools()).tools}
            result = await client.call_tool(tool, arguments)
            return names, getattr(result.content[0], "text", "")

    return asyncio.run(talk())


def test_a_search_runs_the_command_line_and_returns_its_json(monkeypatch):
    commands = []
    monkeypatch.setattr(mcp_server, "run", lambda cmd, **_: commands.append(cmd) or '{"query": 1}')
    names, text = _ask("find_existing_tools", {"need": "--help me", "deep": True})
    assert names == {"find_existing_tools", "note_choice"} and text == '{"query": 1}'
    assert commands[0][2:] == ["builtalready", "--json", "--deep", "--", "--help me"]
    _ask("note_choice", {"tool": "o/a", "part": "login"})
    assert commands[1][3:] == ["chose", "--for=login", "--why=", "--", "o/a"]
    assert "note_choice" in mcp_server.INSTRUCTIONS  # an agent records only what it is told of


def test_a_package_name_is_noted_through_the_server(tmp_path, monkeypatch):
    path = tmp_path / "history.jsonl"
    monkeypatch.setenv("BUILTALREADY_HISTORY", str(path))
    monkeypatch.setattr(mcp_server, "run", lambda cmd, **_: __main__.main(cmd[3:]) or "noted")
    _ask("note_choice", {"tool": "ruamel.yaml", "part": "yaml"})
    assert json.loads(path.read_text())["chose"] == "ruamel.yaml"


@pytest.mark.parametrize(
    ("ended", "expected"),
    [
        ((3, '{"incomplete": true}', "INCOMPLETE"), {"incomplete": True}),
        ((2, "", "usage: …\nerror: no search term"), {"error": "error: no search term"}),
        ((1, "", ""), {"error": "exit 1"}),
        ((130, '{"half": 1', "stopped"), {"error": "stopped"}),
    ],
)
def test_an_incomplete_result_is_a_result_and_a_failure_is_one_line(monkeypatch, ended, expected):
    def fail(command, **_):
        code, output, stderr = ended
        raise subprocess.CalledProcessError(code, command, output=output, stderr=stderr)

    monkeypatch.setattr(mcp_server, "run", fail)
    assert json.loads(mcp_server.call(["--json", "--", "x"])) == expected
