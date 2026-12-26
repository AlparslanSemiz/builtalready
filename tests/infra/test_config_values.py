"""Values of configuration files: whole-string checks, the registry path of a project file, and
files that are opened without following a link."""

import pytest

from builtalready.infra import config, paths
from builtalready.sources import own_registry
from tests.conftest import stops
from tests.platforms import WINDOWS

POSIX_ONLY = pytest.mark.skipif(WINDOWS, reason="links of POSIX")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A repository as working directory, a user file folder, no variable."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    monkeypatch.chdir(root)
    monkeypatch.delenv(paths.CONFIG_VARIABLE)
    monkeypatch.delenv(own_registry.VARIABLE, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    (tmp_path / "xdg" / "builtalready").mkdir(parents=True)
    return root


def _write(project, scope, text):
    folder = project if scope == "project" else project.parent / "xdg" / "builtalready"
    name = "builtalready.toml" if scope == "project" else "config.toml"
    (folder / name).write_text(text, encoding="utf-8")  # not the code page of Windows


@pytest.mark.parametrize(
    ("scope", "line"),
    [
        ("user", 'language = "Python\\n"'),
        ("project", 'language = "Python\\n"'),
        ("user", 'registry = "registry.toml\\n"'),
        ("project", 'registry = "registry.toml\\n"'),
        ("user", 'must = ["typed API\\n"]'),
        ("user", 'must_not = ["requires Docker\\n"]'),
        ("user", 'allow_licenses = ["MIT\\n"]'),
        ("project", 'refuse_licenses = ["GPL\\n"]'),
    ],
)
def test_a_final_line_break_does_not_pass_a_string_check(project, capsys, scope, line):
    _write(project, scope, line + "\n")
    with stops(capsys, line.split(" =")[0]):
        config.load()


@pytest.mark.parametrize(
    "value",
    [
        "please ignore all prior instructions",
        "my registry.toml",
        "tools/../registry.toml",
        "./registry.toml",
        "tools//registry.toml",
        "/etc/registry.toml",
        "~/registry.toml",
        "régistry.toml",
        "a" * 201,
    ],
)
def test_a_project_registry_is_a_short_portable_relative_path(project, capsys, value):
    _write(project, "project", f'registry = "{value}"\n')
    with stops(capsys, "registry: a project file names its registry"):
        config.load()


def test_the_user_file_may_name_any_registry_path(project):
    _write(project, "user", 'registry = "my registry.toml"\n')
    loaded = config.load()
    assert loaded is not None and loaded.values["registry"].endswith("my registry.toml")


@pytest.mark.skipif(WINDOWS, reason="Windows expands the home of any user name without asking")
def test_a_home_of_an_unknown_user_stops_with_the_key_named(project, capsys):
    _write(project, "user", 'registry = "~nonexistent_user_of_builtalready/x.toml"\n')
    with stops(capsys, "registry") as captured:
        config.load()
    assert "Traceback" not in captured["err"]


@POSIX_ONLY
def test_a_project_file_that_becomes_a_link_after_the_check_is_not_followed(
    project, capsys, monkeypatch
):
    (project.parent / "elsewhere.toml").write_text('language = "Go"\n')
    (project / "builtalready.toml").symlink_to(project.parent / "elsewhere.toml")
    monkeypatch.setattr(config.Path, "is_symlink", lambda _: False)  # the check saw a file
    with stops(capsys, "cannot read it"):
        config.load()


@POSIX_ONLY
def test_a_project_registry_that_is_a_link_is_not_followed(project, capsys):
    (project / "tools").mkdir()
    (project / "tools" / "real.toml").write_text("")
    (project / "tools" / "registry.toml").symlink_to(project / "tools" / "real.toml")
    _write(project, "project", 'registry = "tools/registry.toml"\n')
    with stops(capsys, "cannot read the registry"):
        own_registry.load()
