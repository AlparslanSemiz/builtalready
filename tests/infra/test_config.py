"""Configuration files: where they are found, their order, their checks and the switch."""

import json

import pytest

from builtalready.cli import find, setup
from builtalready.core import judging, spec_rules
from builtalready.infra import config, paths
from builtalready.llm import need_spec
from builtalready.search import pipeline
from builtalready.sources import registry
from tests.conftest import stops

REGISTRY = '[[tools]]\nname = "lychee"\nurl = "https://github.com/lycheeverse/lychee"\n'
REGISTRY += 'status = "in_use"\nnote = "links"\n'


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A repository with a subdirectory as working directory, a user file, and no variable."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / "src" / "deep").mkdir(parents=True)
    monkeypatch.chdir(root / "src" / "deep")
    monkeypatch.delenv(paths.CONFIG_VARIABLE)
    monkeypatch.delenv(registry.VARIABLE, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    (tmp_path / "xdg" / "builtalready").mkdir(parents=True)
    return root


def _user(project, text):
    (project.parent / "xdg" / "builtalready" / "config.toml").write_text(text)


def test_the_project_file_is_found_upwards_and_merged_over_the_user_file_key_by_key(project):
    _user(project, 'language = "Go"\nplatform = "Linux"\nrefuse_licenses = ["GPL-3.0"]\n')
    (project / "builtalready.toml").write_text('language = "Python"\nrefuse_licenses = ["MPL"]\n')
    loaded = config.load()
    assert loaded is not None
    assert [scope for scope, _ in loaded.files] == ["user", "project"]
    assert loaded.values == {"language": "Python", "platform": "Linux", "refuse_licenses": ["MPL"]}
    assert loaded.origin == {
        "language": "project",
        "platform": "user",
        "refuse_licenses": "project",
    }


def test_the_search_upwards_stops_at_the_repository_root_and_before_home(project, monkeypatch):
    (project.parent / "builtalready.toml").write_text('language = "Go"\n')  # above the repository
    assert config.locate() == []
    (project / ".git").rmdir()  # no repository: the search goes on, but not into home
    monkeypatch.setattr(paths.Path, "home", lambda: project.parent)
    assert config.locate() == []
    monkeypatch.setattr(paths.Path, "home", lambda: project.parent.parent)
    assert config.locate() == [("project", project.parent / "builtalready.toml")]


def test_the_variable_names_the_only_file_or_switches_all_off(project, monkeypatch, tmp_path):
    _user(project, 'language = "Go"\n')
    (project / "builtalready.toml").write_text('language = "Python"\n')
    monkeypatch.setenv(paths.CONFIG_VARIABLE, "/dev/null")
    assert config.load() is None
    named = tmp_path / "named.toml"
    named.write_text('platform = "macOS"\n')
    monkeypatch.setenv(paths.CONFIG_VARIABLE, str(named))
    loaded = config.load()
    assert loaded is not None and loaded.values == {"platform": "macOS"}


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ('langauge = "Python"\n', "langauge"),
        ('language = 3\nmust = ["a"]\n', "language"),
        ('must = "a"\n', "must"),
        ('refuse_licenses = ["BSL-1.0"]\n', "refuse_licenses: BSL-1.0"),
        ('registry = "../../outside.toml"\n', "registry"),
        ("language = [\n", "cannot read"),
    ],
)
def test_a_wrong_key_type_license_or_path_stops_with_the_key_named(project, capsys, text, named):
    (project / "builtalready.toml").write_text(text)
    with stops(capsys, named):
        config.load()
    assert "Traceback" not in capsys.readouterr().err


def test_a_project_file_of_another_user_is_not_read(project, monkeypatch, capsys):
    (project / "builtalready.toml").write_text('language = "Python"\n')
    monkeypatch.setattr(config.os, "getuid", lambda: 4242)
    with stops(capsys, "another user"):
        config.load()


def test_the_registry_counts_from_the_file_and_the_variable_beats_it(project, monkeypatch):
    (project / "tools").mkdir()
    (project / "tools" / "registry.toml").write_text(REGISTRY)
    (project / "builtalready.toml").write_text('registry = "tools/registry.toml"\n')
    assert registry.own_path() == (project / "tools" / "registry.toml").resolve()
    assert registry.load()["tools"][0]["name"] == "lychee"
    monkeypatch.setenv(registry.VARIABLE, "/elsewhere.toml")
    assert str(registry.own_path()) == "/elsewhere.toml"


def test_a_project_file_is_named_on_standard_error_once(project, capsys):
    (project / "builtalready.toml").write_text('language = "Python"\n')
    config.load()
    config.load()
    assert capsys.readouterr().err.count("defaults from the project file") == 1


def test_measurements_read_no_file(project, monkeypatch):
    (project / "builtalready.toml").write_text('language = "Python"\n')
    seen = []
    monkeypatch.setattr(find.exam, "execute", lambda *_: seen.append(config.load()))
    find.main(["--exam", "questions.toml"])
    assert seen == [None] and config.load() is not None


def test_a_refused_license_reaches_the_judge_in_the_wording_of_the_license_check(project):
    (project / "builtalready.toml").write_text(
        'refuse_licenses = ["GPL-3.0"]\nallow_licenses = ["MIT", "Apache-2.0"]\n'
    )
    loaded = config.load()
    assert loaded is not None
    conditions = spec_rules.conditions(need_spec.with_defaults(None, loaded.values))
    assert [entry["text"] for entry in conditions] == [
        "licensed under MIT or Apache-2.0",
        "licensed under GPL-3.0",
    ]
    assert {entry["origin"] for entry in conditions} == {"stated"}  # it can eliminate
    for license_, states in (("GPL-3.0", ["violated", "violated"]), ("MIT", ["met", "met"])):
        candidate = {"name": "o/a", "description": "", "license": license_}
        assert list(judging.proven(candidate, conditions, []).values()) == states


def _scan(monkeypatch):
    taken = []

    def scan(query, area=None, **extra):
        taken.append(extra.get("model"))
        result = {"query": query, "registry_matches": [], "sources_checked": ["hn"]}
        return result | {"unavailable": {}, "candidates": []}

    monkeypatch.setattr(pipeline, "scan", scan)
    return taken


def test_the_call_beats_the_files_and_the_result_says_what_took_part(project, monkeypatch, capsys):
    (project / "builtalready.toml").write_text(
        'language = "Python"\nplatform = "Linux"\nmust_not = ["requires Docker"]\n'
    )
    spec = project / "spec.json"
    spec.write_text(json.dumps({"job": "markdown linter", "language": "Rust", "must": ["fast"]}))
    taken = _scan(monkeypatch)
    find.main(["markdown linter", "--spec-json", str(spec), "--json", "--no-model"])
    given = taken[0].given
    assert given["language"]["value"] == "Rust" and given["platform"]["value"] == "Linux"
    assert [entry["text"] for entry in given["must_not"]] == ["requires Docker"]
    defaults = json.loads(capsys.readouterr().out)["defaults"]
    assert defaults["keys"] == {"platform": "project", "must_not": "project"}
    assert defaults["files"] == [{"scope": "project", "path": str(project / "builtalready.toml")}]
    assert defaults["conditions"] == [{"kind": "must_not", "text": "requires Docker"}]
    assert defaults["judged"] is False


def test_a_quick_search_lists_the_defaults_but_does_not_pretend_to_check_them(
    project, monkeypatch, capsys
):
    (project / "builtalready.toml").write_text('refuse_licenses = ["copyleft"]\n')
    taken = _scan(monkeypatch)
    find.main(["markdown linter", "--no-model"])
    assert taken == [False]  # no spec, no judge: the quick path is unchanged
    output = capsys.readouterr()
    assert "Defaults from project" in output.out and "not checked" in output.out
    assert "must not: licensed under copyleft" in output.out
    assert "defaults from the project file" in output.err


def test_too_many_conditions_of_call_and_files_together_are_a_usage_error(project, capsys):
    (project / "builtalready.toml").write_text(f"must = {json.dumps([str(i) for i in range(8)])}\n")
    with stops(capsys, "at most 8"):
        find.main(["markdown linter", "--must", "one more"])


def test_status_shows_the_files_that_take_part(project, monkeypatch, capsys):
    (project / "builtalready.toml").write_text('language = "Python"\n')
    monkeypatch.setattr(setup, "_access", dict)
    setup.status(["--json"])
    shown = json.loads(capsys.readouterr().out)["configuration"]
    assert shown == [{"scope": "project", "path": str(project / "builtalready.toml")}]
