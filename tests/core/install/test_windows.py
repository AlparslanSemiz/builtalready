"""The README's own command for Windows, and the record that proves it."""

import json

import pytest

from builtalready.core.install import windows
from builtalready.core.view import brief
from builtalready.sources import remote_search
from builtalready.sources.registries import windows_packages
from tests import factories

LYCHEE = "winget install --id lycheeverse.lychee -e --source winget"
BAT_COMMAND = "winget install --id sharkdp.bat -e --source winget"
BAT = "https://github.com/sharkdp/bat/releases/download/v1/bat.zip"


@pytest.mark.parametrize(
    ("readme", "repo", "expected"),
    [
        (
            "scoop install lychee\n\nwinget install --id lycheeverse.lychee",
            "lycheeverse/lychee",
            [LYCHEE, "scoop install main/lychee"],
        ),
        ("| Scoop | `scoop install zoxide` |", "ajeetdsouza/zoxide", ["scoop install main/zoxide"]),
        ("First `winget install Git.Git`.", "o/tool", []),  # what it needs
        ("$ choco install ripgrep", "BurntSushi/ripgrep", []),  # no record that proves it
        ("Do not use `scoop install widget`, it is not ours.", "acme/widget", []),
        ("Never run `winget install Evil.widget`.", "acme/widget", []),
        ("Install it with winget.", "o/tool", []),
    ],
)
def test_the_commands_of_the_readme(readme, repo, expected):
    assert windows.commands(readme, repo) == expected


def test_a_record_proves_the_package_only_if_every_download_is_the_projects():
    own, other = f"- InstallerUrl: {BAT}\n", "  InstallerUrl: https://evil.example/bat.exe\n"
    assert windows.winget_is_of(own, "sharkdp/bat")
    assert not windows.winget_is_of(own + other, "sharkdp/bat")
    assert not windows.winget_is_of(own, "evil/bat")
    assert not windows.winget_is_of("", "sharkdp/bat")
    scoop = {"architecture": {"64bit": {"url": BAT}}, "autoupdate": {"url": "https://x/$version"}}
    assert windows.scoop_is_of(json.dumps(scoop), "sharkdp/bat")
    assert not windows.scoop_is_of(json.dumps({"url": [BAT, "https://x.example"]}), "sharkdp/bat")
    assert not windows.scoop_is_of("not json", "sharkdp/bat")
    assert windows.newest(["0.9.0", "0.26.1", ".validation"]) == "0.26.1"


def test_only_a_proven_command_reaches_the_row(monkeypatch):
    folder = "repos/microsoft/winget-pkgs/contents/manifests/s/sharkdp/bat"
    answers = {
        folder: json.dumps([{"name": "0.9.0"}, {"name": "0.26.1"}]),
        f"{folder}/0.26.1/sharkdp.bat.installer.yaml": f"InstallerUrl: {BAT}",
    }

    def read(path, raw=False):
        if path not in answers:
            raise remote_search.Unavailable("404")
        return answers[path]

    monkeypatch.setattr(remote_search, "read_github", read)
    brew = [{"manager": "brew", "name": "bat", "confirmed_by": "homebrew"}]

    def row(command):
        return factories.candidate("sharkdp/bat", packages=brew, windows_said=[command])

    proven, unknown = row(BAT_COMMAND), row("scoop install main/bat")
    monkeypatch.setattr(brief, "ON_WINDOWS", False)
    windows_packages.add([proven])
    assert "windows_command" not in proven
    monkeypatch.setattr(brief, "ON_WINDOWS", True)
    windows_packages.add([proven, unknown])
    assert proven["windows_command"] == BAT_COMMAND
    assert "windows_command" not in unknown
