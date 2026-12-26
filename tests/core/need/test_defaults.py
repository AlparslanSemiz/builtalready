"""What a configuration file may say and how its conditions are shown (pure)."""

import pytest

from builtalready.core.need import defaults

PATH_LIMIT = "a" * 200


@pytest.mark.parametrize("path", ["own.toml", "lists/own.toml", PATH_LIMIT])
def test_a_project_file_may_name_a_short_relative_registry(path):
    assert defaults.problems("project", {"registry": path}) == []


@pytest.mark.parametrize(
    "path", ["/etc/own.toml", "C:\\own.toml", "own list.toml", PATH_LIMIT + "a"]
)
def test_a_project_file_may_not_name_any_other_registry_path(path):
    (problem,) = defaults.problems("project", {"registry": path})
    assert problem.startswith("registry: a project file names its registry by a relative path")
    assert defaults.problems("user", {"registry": path}) == []


def test_free_text_conditions_stand_only_outside_a_project_file():
    data = {"must": ["works offline"]}
    (problem,) = defaults.problems("project", data)
    assert problem.startswith("must: free text may stand only in the user file")
    assert defaults.problems("user", data) == []


def test_a_license_name_that_the_check_cannot_decide_exactly_is_refused():
    (problem,) = defaults.problems("user", {"allow_licenses": ["mit", "GPL-2.0"]})
    assert problem.startswith("allow_licenses: GPL-2.0 is not one of MIT, ")


def test_the_defaults_line_names_the_files_and_the_keys_in_effect():
    view = defaults.view([("user", "/u.toml")], {"registry": "user"}, {}, judged=True)
    assert defaults.line(view) == "Defaults from user /u.toml: registry"
