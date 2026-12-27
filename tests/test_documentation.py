"""The documentation keeps up with the code: variables, commands and links."""

import inspect
import json
import re
import tomllib
from pathlib import Path

import pytest

from builtalready.__main__ import COMMANDS
from builtalready.cli import options
from builtalready.core import quality
from builtalready.core.install import ownership

ROOT = Path(__file__).parents[1]
PAGES = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *(ROOT / "skills").rglob("*.md")]
MAIN = "https://github.com/AlparslanSemiz/builtalready/blob/main/"
CODE = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py"))


def test_every_environment_variable_is_documented_and_exists():
    document = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
    pattern = r"BUILTALREADY_[A-Z]+(?:_[A-Z]+)*"
    assert set(re.findall(pattern, document)) == set(re.findall(pattern, CODE))


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_the_install_commands_name_the_current_release(page):
    """The newest `main` is unreviewed for whoever installs; so each address has the version tag."""
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    text = page.read_text(encoding="utf-8") if page.name != "CHANGELOG.md" else ""
    tags = re.findall(r"git\+https://github\.com/AlparslanSemiz/builtalready(\S*?)[\s\"`']", text)
    assert set(tags) <= {f"@v{version['version']}"}


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_documented_commands_flags_and_links_exist(page):
    text = page.read_text(encoding="utf-8")
    flags = {f for action in options.build_parser()._actions for f in action.option_strings}
    blocks = "\n".join(re.findall(r"(?s)```(?:sh|console)\n(.*?)```", text))
    for line in re.findall(r"(?m)^(?:\$ )?builtalready (.*)$", blocks):
        first = line.split()[0]
        assert first.startswith(('"', "-", "<")) or first in COMMANDS, line
        if first not in COMMANDS:
            assert set(re.findall(r"(?<!\S)--[a-z-]+", line)) <= flags, line
    for link in re.findall(r"\]\((?!https?://|#)([^)#]+)", text):
        assert page.name != "README.md", (
            f"PyPI shows this page too, a relative link is dead there: {link}"
        )
        assert (page.parent / link).exists(), link
    for link in re.findall(rf"\]\({re.escape(MAIN)}([^)#]+)", text):
        assert (ROOT / link).exists(), link


def test_plugin_files_have_the_version_of_the_package():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    for file in ("plugin.json", ".claude-plugin/plugin.json"):
        assert json.loads((ROOT / file).read_text())["version"] == version, file


def test_the_session_reminder_of_the_plugin_is_the_line_that_the_documentation_recommends():
    hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
    command = hooks["SessionStart"][0]["hooks"][0]["command"]
    # one quoted argument each, no other shell syntax: the reminder, or how to install the command
    said = re.fullmatch(
        r"command -v builtalready >/dev/null 2>&1 && echo '([^']+)' \|\| echo '[^']+'", command
    )
    assert said is not None
    reminder = said[1]
    page = (ROOT / "docs/agents.md").read_text(encoding="utf-8")
    assert reminder in " ".join(page.split())


def test_every_key_of_the_configuration_file_is_documented_and_nothing_else_is_promised():
    document = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
    table = document.split("**Keys.**", 1)[1].split("\n\n", 2)[1]
    documented = set(re.findall(r"(?m)^\| `(\w+)`", table))
    schema = json.loads((ROOT / "src/builtalready/data/schemas/config.json").read_text())
    assert documented == set(schema["properties"])


def test_every_address_that_the_code_names_is_in_the_table_of_addresses():
    """A new service must be written down: SECURITY.md points to this table for what leaves your
    computer. The addresses of the curated lists are in `data/hubs.toml`."""
    links_only = {"no-color.org", "www.npmjs.com"}  # shown to the reader, never requested
    files = [*(ROOT / "src").rglob("*.py"), ROOT / "src/builtalready/data/sources.toml"]
    text = "\n".join(file.read_text(encoding="utf-8") for file in files)
    named = set(re.findall(r"https://([a-z0-9-]+(?:\.[a-z0-9-]+)+)", text)) - links_only
    page = (ROOT / "docs" / "data-sources.md").read_text(encoding="utf-8")
    table = page.split("## Addresses", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"`([a-z0-9-]+(?:\.[a-z0-9-]+)+)`", table))
    assert named - documented == set(), "add these to the table in docs/data-sources.md"
    assert documented - named == set(), "these are no longer used"


def test_every_command_for_users_is_listed_in_the_help():
    internal = {"find", "embedding-search", "remind"}  # default; own process; the plugin's hook
    listed = set(re.findall(r"(?m)^  ([a-z-]+) ", options.DESCRIPTION.split("commands (", 1)[1]))
    wanted = {name for name in COMMANDS if not name.startswith("build-")} - internal
    assert wanted <= listed


def test_every_option_of_a_search_is_documented():
    """The README names those for everybody, evaluation.md those that measure."""
    pages = [page.read_text(encoding="utf-8") for page in PAGES if page.name != "CHANGELOG.md"]
    named = set(re.findall(r"--[a-z][a-z-]*", " ".join(pages))) | {"--version"}
    given = [a.option_strings for a in options.build_parser()._actions if a.option_strings]
    assert not [names for names in given if not named & set(names)]


def test_every_warning_about_a_tool_is_documented():
    notes = re.findall(
        r'^\s+\("([a-z][^"]+)", ', inspect.getsource(quality.quality_notes), re.MULTILINE
    )
    assert len(notes) >= 7
    page = (ROOT / "docs" / "json-output.md").read_text(encoding="utf-8")
    section = page.split("## Notes about a tool")[1].split("Neutral notes")[0]
    assert not [note for note in notes if f"`{note}`" not in section]


def test_the_marketplace_installs_the_tag_of_this_version():
    """`./` would give everybody the newest `main`, hooks included."""
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    assert marketplace["plugins"][0]["source"]["ref"] == f"v{version['version']}", (
        "set `ref` in .claude-plugin/marketplace.json to the new tag"
    )


def test_the_use_that_security_md_promises_is_the_one_of_the_code():
    promised = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    month, total = ownership.MUCH["monthly_downloads"], ownership.MUCH["total_downloads"]
    assert f"at least {month:,} downloads a month or {total:,} in total" in promised
    assert f"and {ownership.MUCH_DEPENDED_ON} dependent repositories" in promised
