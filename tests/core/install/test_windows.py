"""The README's own command for Windows."""

import pytest

from builtalready.core.install import windows


@pytest.mark.parametrize(
    ("readme", "repo", "expected"),
    [
        (
            "scoop install lychee\n\nwinget install --id lycheeverse.lychee",
            "lycheeverse/lychee",
            "winget install lycheeverse.lychee",
        ),
        ("| Scoop | `scoop install zoxide` |", "ajeetdsouza/zoxide", "scoop install zoxide"),
        ("$ choco install ripgrep", "BurntSushi/ripgrep", "choco install ripgrep"),
        ("First `winget install Git.Git`.", "o/tool", ""),  # what it needs
        ("winget install evil.tool; rm -rf x", "o/tool", "winget install evil.tool"),
        ("Install it with winget.", "o/tool", ""),
    ],
)
def test_the_command_of_the_readme(readme, repo, expected):
    assert windows.command(readme, repo) == expected
