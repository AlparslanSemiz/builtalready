"""`much_used` rests on the counts of the package itself."""

from builtalready.sources.registries import package_use
from tests.factories import candidate


def _package(manager, name, **fields):
    return {"manager": manager, "name": name, "confirmed_by": "manifest", "signed": False} | fields


def test_the_counts_of_the_crate_do_not_speak_for_the_name_on_pypi(monkeypatch):
    asked = []
    monkeypatch.setattr(
        package_use.ecosystems, "facts_of", lambda *key: asked.append(key) or {"dependents": 1}
    )
    row = candidate(
        "o/widget",
        ecosystem="cargo",
        package=("widget", "1"),
        monthly_downloads=5_000_000,
        dependents=400,
        packages=[_package("pypi", "widget"), _package("cargo", "widget")],
    )
    package_use.note([row])
    assert asked == [("pypi", "widget")]
    assert [package["much_used"] for package in row["packages"]] == [False, True]


def test_no_answer_and_a_signed_package_get_no_mark(monkeypatch):
    def fail(*_):
        raise OSError("down")

    monkeypatch.setattr(package_use.ecosystems, "facts_of", fail)
    row = candidate("o/a", packages=[_package("npm", "a"), _package("npm", "b", signed=True)])
    package_use.note([row])
    assert not any("much_used" in package for package in row["packages"])
