"""Searches and measurements with configuration files: exams and the golden run read none, and a
search without a file is the same as one without the feature."""

import pytest

from builtalready.cli import find
from builtalready.infra import config, paths
from builtalready.search import pipeline
from builtalready.sources import own_registry
from tests import factories


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A repository as working directory, an empty user file folder, no variable."""
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "repo")
    monkeypatch.delenv(paths.CONFIG_VARIABLE)
    monkeypatch.delenv(own_registry.VARIABLE, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    return tmp_path / "repo"


@pytest.mark.parametrize(
    ("argv", "runner"), [(["--exam", "q.toml"], "execute"), (["--golden"], "golden")]
)
def test_measurements_read_no_file(project, monkeypatch, argv, runner):
    (project / "builtalready.toml").write_text('language = "Python"\n')
    seen = []
    monkeypatch.setattr(find.exam, runner, lambda *_, **__: seen.append(config.load()))
    read = config._read  # any read inside the measurement fails loudly
    monkeypatch.setattr(config, "_read", lambda *_: pytest.fail("a configuration file was read"))
    find.main(argv)
    assert seen == [None]
    monkeypatch.setattr(config, "_read", read)
    assert config.load() is not None


def test_a_quick_search_marks_a_license_that_breaks_the_rules_of_the_project(
    project, monkeypatch, capsys
):
    (project / "builtalready.toml").write_text('allow_licenses = ["MIT"]\n')
    rows = [
        factories.candidate("o/a", license="AGPL-3.0"),
        factories.candidate("o/b", license="MIT"),
    ]
    monkeypatch.setattr(pipeline, "scan", lambda *_, **__: factories.result(*rows))
    find.main(["markdown linter", "--table"])
    marked = [row for row in capsys.readouterr().out.splitlines() if "contradicts" in row]
    assert len(marked) == 1 and "license AGPL-3.0 contradicts your license condition" in marked[0]


@pytest.mark.parametrize("argv", [["--no-model"], ["--no-model", "--must", "fast"], ["--json"]])
def test_without_a_file_the_search_is_the_same_as_without_the_feature(
    project, monkeypatch, capsys, argv
):
    def run():
        calls = []
        monkeypatch.setattr(pipeline, "scan", lambda *a, **k: calls.append((a, k)) or {
            "query": a[0], "registry_matches": [], "sources_checked": ["hn"], "unavailable": {},
            "candidates": [],
        })  # fmt: skip
        find.main(["markdown linter", *argv])
        return calls, capsys.readouterr()

    with_feature = run()  # no file exists: nothing to read
    monkeypatch.setattr(config, "load", lambda: None)
    without_feature = run()
    assert repr(with_feature[0]) == repr(without_feature[0])
    assert with_feature[1] == without_feature[1] and "Defaults" not in with_feature[1].out
