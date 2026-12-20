"""`builtalready init`: the skill and our hooks go into a project; nothing else there changes."""

import json

import pytest

from builtalready.cli import init

OURS = json.loads(init.packaged("hooks.json"))["hooks"]
SESSION = OURS["SessionStart"][0]["hooks"][0]["command"]


def _commands(settings, event):
    return [hook["command"] for group in settings["hooks"][event] for hook in group["hooks"]]


def _run(folder, capsys):
    init.main([str(folder)])
    return capsys.readouterr().out


def test_a_fresh_folder_gets_the_skill_and_every_hook(tmp_path, capsys):
    out = _run(tmp_path, capsys)
    assert (tmp_path / init.SKILL).read_bytes() == init.packaged("SKILL.md")
    assert json.loads((tmp_path / init.SETTINGS).read_text()) == {"hooks": OURS}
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
    assert _commands(result, "Stop") == ["make lint", *_commands({"hooks": OURS}, "Stop")]
    assert _commands(result, "SessionStart") == [SESSION]


def test_a_second_run_changes_nothing_and_says_so(tmp_path, capsys):
    _run(tmp_path, capsys)
    files = (tmp_path / init.SETTINGS, tmp_path / init.SKILL)
    before = [path.stat().st_mtime_ns for path in files]
    out = _run(tmp_path, capsys)
    assert out.count(": unchanged") == 2
    assert [path.stat().st_mtime_ns for path in files] == before


def test_an_older_text_of_ours_is_replaced_in_its_place(tmp_path, capsys):
    _run(tmp_path, capsys)
    (tmp_path / init.SKILL).write_text("an older skill")
    settings = json.loads((tmp_path / init.SETTINGS).read_text())
    hooks = settings["hooks"]
    hooks["SessionStart"][0]["hooks"][0]["command"] = "echo 'use the builtalready skill'"
    hooks["Stop"][0]["hooks"][0]["command"] = "builtalready remind 2>/dev/null || true"
    (tmp_path / init.SETTINGS).write_text(json.dumps(settings))
    out = _run(tmp_path, capsys)
    assert (tmp_path / init.SKILL).read_bytes() == init.packaged("SKILL.md")
    assert json.loads((tmp_path / init.SETTINGS).read_text()) == {"hooks": OURS}
    assert "updated the SessionStart hook, updated the Stop hook" in out


def test_settings_that_are_not_valid_json_stop_it_and_nothing_changes(tmp_path, capsys):
    (tmp_path / ".claude").mkdir()
    (tmp_path / init.SETTINGS).write_text('{"hooks": {,}')
    with pytest.raises(SystemExit) as stopped:
        _run(tmp_path, capsys)
    assert stopped.value.code == 2
    assert (tmp_path / init.SETTINGS).read_text() == '{"hooks": {,}'
    assert not (tmp_path / init.SKILL).exists()
    assert "not valid JSON" in capsys.readouterr().err
