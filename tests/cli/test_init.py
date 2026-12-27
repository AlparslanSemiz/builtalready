"""`builtalready init`: the skill and our hooks go into a project; nothing else there changes."""

import json

import pytest

from builtalready.cli import init
from builtalready.core.agent import project_hooks
from tests.conftest import stops
from tests.platforms import WINDOWS


def _ours() -> dict:
    """Our hooks, read when a test asks: a missing packaged file fails tests, not collection."""
    return json.loads(init.packaged("hooks.json"))["hooks"]


def _session() -> str:
    return _ours()["SessionStart"][0]["hooks"][0]["command"]


def _commands(settings, event):
    return [hook["command"] for group in settings["hooks"][event] for hook in group["hooks"]]


def _run(folder, capsys):
    init.main([str(folder)])
    return capsys.readouterr().out


def test_a_fresh_folder_gets_the_skill_and_every_hook(tmp_path, capsys):
    out = _run(tmp_path, capsys)
    assert (tmp_path / init.SKILL).read_bytes() == init.packaged("SKILL.md")
    assert json.loads((tmp_path / init.SETTINGS).read_text()) == {"hooks": _ours()}
    assert out.count(": created") == 2


def test_other_keys_and_hooks_stay_and_ours_are_added_once(tmp_path, capsys):
    other = {"type": "command", "command": "make lint"}
    settings = {
        "permissions": {"allow": ["Bash(make:*)"]},
        "hooks": {"Stop": [{"hooks": [other]}], "PreToolUse": [{"matcher": "Bash", "hooks": []}]},
        "model": "sonnet",
    }
    (tmp_path / ".claude").mkdir()
    (tmp_path / init.SETTINGS).write_text(json.dumps(settings))
    _run(tmp_path, capsys)
    _run(tmp_path, capsys)
    result = json.loads((tmp_path / init.SETTINGS).read_text())
    assert list(result) == ["permissions", "hooks", "model"]
    assert result["permissions"] == settings["permissions"]
    assert result["hooks"]["PreToolUse"] == settings["hooks"]["PreToolUse"]
    assert _commands(result, "Stop") == ["make lint", *_commands({"hooks": _ours()}, "Stop")]
    assert _commands(result, "SessionStart") == [_session()]


def test_a_second_run_changes_nothing_and_says_so(tmp_path, capsys):
    _run(tmp_path, capsys)
    files = (tmp_path / init.SETTINGS, tmp_path / init.SKILL)
    before = [path.stat().st_mtime_ns for path in files]
    out = _run(tmp_path, capsys)
    assert out.count(": unchanged") == 2
    assert [path.stat().st_mtime_ns for path in files] == before


def test_an_older_text_of_ours_is_replaced_in_its_place(tmp_path, capsys, monkeypatch):
    earlier = {"SessionStart": ("echo 'use the builtalready skill'",)}
    earlier |= {"Stop": ("builtalready remind 2>/dev/null || true",)}
    monkeypatch.setattr(project_hooks, "EARLIER", earlier)
    _run(tmp_path, capsys)
    (tmp_path / init.SKILL).write_text("an older skill")
    settings = json.loads((tmp_path / init.SETTINGS).read_text())
    hooks = settings["hooks"]
    hooks["SessionStart"][0]["hooks"][0]["command"] = "echo 'use the builtalready skill'"
    hooks["Stop"][0]["hooks"][0]["command"] = "builtalready remind 2>/dev/null || true"
    (tmp_path / init.SETTINGS).write_text(json.dumps(settings))
    out = _run(tmp_path, capsys)
    assert (tmp_path / init.SKILL).read_bytes() == init.packaged("SKILL.md")
    assert json.loads((tmp_path / init.SETTINGS).read_text()) == {"hooks": _ours()}
    assert "updated the SessionStart hook, updated the Stop hook" in out


@pytest.mark.parametrize(
    ("text", "message"),
    [('{"hooks": {,}', "not valid JSON"), (r'{"model": "\ud800"}', "surrogates not allowed")],
)
def test_settings_that_cannot_be_read_or_written_back_stop_it_and_nothing_changes(
    tmp_path, capsys, text, message
):
    (tmp_path / ".claude").mkdir()
    (tmp_path / init.SETTINGS).write_text(text)
    with pytest.raises(SystemExit) as stopped:
        _run(tmp_path, capsys)
    assert stopped.value.code == 2
    assert (tmp_path / init.SETTINGS).read_text() == text
    assert not (tmp_path / init.SKILL).exists()
    assert message in capsys.readouterr().err


def test_a_hook_of_the_user_that_names_builtalready_stays_and_ours_is_added(tmp_path, capsys):
    mine = ["echo 'remember the builtalready skill and rule X'", "builtalready remind | logger"]
    settings = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": mine[0]}]}]}}
    settings["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": mine[1]}]}]
    (tmp_path / ".claude").mkdir()
    (tmp_path / init.SETTINGS).write_text(json.dumps(settings))
    _run(tmp_path, capsys)
    result = json.loads((tmp_path / init.SETTINGS).read_text())
    assert _commands(result, "SessionStart") == [mine[0], _session()]
    assert _commands(result, "Stop") == [mine[1], *_commands({"hooks": _ours()}, "Stop")]


@pytest.mark.parametrize("variable", ["HOME", "CLAUDE_CONFIG_DIR"])
def test_an_agent_profile_is_refused(tmp_path, capsys, monkeypatch, variable):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv(variable, str(tmp_path if variable == "HOME" else tmp_path / ".claude"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # the home folder on Windows
    if variable != "HOME":
        monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "elsewhere"))
    with pytest.raises(SystemExit) as stopped:
        _run(tmp_path, capsys)
    assert stopped.value.code == 2
    assert "agent profile" in capsys.readouterr().err
    assert not (tmp_path / ".claude").exists()


def test_a_file_that_cannot_be_written_means_a_non_zero_exit(tmp_path, capsys, monkeypatch):
    write = init.write_atomic

    def failing(path, payload):
        if path.name == "settings.json":
            raise PermissionError(13, "Permission denied")
        write(path, payload)

    monkeypatch.setattr(init, "write_atomic", failing)
    with pytest.raises(SystemExit) as stopped:
        _run(tmp_path, capsys)
    assert stopped.value.code == 1
    assert (tmp_path / init.SKILL).exists()
    assert ".claude/settings.json: not written" in capsys.readouterr().err.replace("\\", "/")


@pytest.mark.skipif(WINDOWS, reason="a symbolic link needs extra rights on Windows")
def test_a_link_out_of_the_project_folder_is_refused(tmp_path, capsys):
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / ".claude").symlink_to(outside)
    with pytest.raises(SystemExit) as stopped:
        _run(project, capsys)
    assert stopped.value.code == 2
    assert "link out of the project folder" in capsys.readouterr().err
    assert not list(outside.iterdir())


def test_a_missing_packaged_file_is_named(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(init, "DATA", tmp_path / "data")
    monkeypatch.setattr(init, "REPOSITORY", tmp_path / "repository")
    with pytest.raises(SystemExit) as stopped:
        _run(tmp_path, capsys)
    assert stopped.value.code == 2
    assert "this installation lacks" in capsys.readouterr().err


def test_further_copies_of_ours_go_but_a_group_with_a_matcher_stays(tmp_path, capsys):
    stop = _ours()["Stop"][0]["hooks"][0]
    make = {"type": "command", "command": "make"}
    stops = [
        {"hooks": [dict(stop)]},
        {"matcher": "x", "hooks": [dict(stop)]},
        {"hooks": [make, dict(stop)]},
        {"hooks": [dict(stop)]},
    ]
    (tmp_path / ".claude").mkdir()
    (tmp_path / init.SETTINGS).write_text(json.dumps({"hooks": {"Stop": stops}}))
    _run(tmp_path, capsys)
    result = json.loads((tmp_path / init.SETTINGS).read_text())["hooks"]["Stop"]
    assert result == [{"hooks": [stop]}, {"matcher": "x", "hooks": [stop]}, {"hooks": [make]}]


def test_a_hook_whose_command_is_not_text_stays(tmp_path, capsys):
    odd = {"type": "command", "command": ["echo", "hi"]}
    (tmp_path / ".claude").mkdir()
    (tmp_path / init.SETTINGS).write_text(json.dumps({"hooks": {"Stop": [{"hooks": [odd]}]}}))
    _run(tmp_path, capsys)
    result = json.loads((tmp_path / init.SETTINGS).read_text())
    assert result["hooks"]["Stop"][0] == {"hooks": [odd]}
    assert _commands(result, "SessionStart") == [_session()]


def test_a_folder_where_the_settings_belong_is_named_with_the_reason(tmp_path, capsys):
    (tmp_path / init.SETTINGS).mkdir(parents=True)
    with stops(capsys, "settings.json cannot be read (not a regular file)"):
        _run(tmp_path, capsys)


def test_a_skill_with_windows_line_ends_is_unchanged(tmp_path, capsys):
    """Git on Windows may check the file out with other line ends."""
    _run(tmp_path, capsys)
    skill = tmp_path / init.SKILL
    text = skill.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    skill.write_bytes(text)
    assert _run(tmp_path, capsys).count(": unchanged") == 2
    assert skill.read_bytes() == text


def test_the_matcher_of_a_hook_is_written_too(tmp_path, capsys):
    _run(tmp_path, capsys)
    group = json.loads((tmp_path / init.SETTINGS).read_text())["hooks"]["SubagentStart"][0]
    assert "Explore" in group["matcher"]
    test, printed = group["hooks"][0]["command"].split(" && echo '")
    assert test.startswith("command -v builtalready ")  # silent where nothing can search
    printed = printed.removesuffix("' || true")
    text = json.loads(printed)["hookSpecificOutput"]["additionalContext"]
    assert f" echo '{text}' " in _session()  # the same words for the main agent and its subagents
