"""What a registry says about a package is told as what it is."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from builtalready.core import candidate_rows
from builtalready.core.install import brew_search, ownership, package_mentions
from builtalready.core.selection import ranking
from builtalready.core.texts import package_records
from builtalready.core.view import render
from builtalready.infra import net_errors
from builtalready.search import own_registry_match
from builtalready.sources import enrich, remote_search
from builtalready.sources.registries import (
    deps_dev,
    ecosystems,
    homebrew,
    package_claims,
    package_names,
    registry_records,
)
from tests import factories


@pytest.mark.parametrize(
    ("title", "advisories", "status"),
    [
        ("`structopt` is in maintenance mode", [], "unmaintained"),
        ("Out-of-bounds read in structopt", ["RUSTSEC-2022-0104"], None),
    ],
)
def test_a_notice_of_no_maintenance_is_no_vulnerability(monkeypatch, title, advisories, status):
    row = factories.candidate("o/a", advisories=["RUSTSEC-2022-0104"])
    monkeypatch.setattr(package_names, "_registered", lambda *_: ([], []))
    monkeypatch.setattr(remote_search, "read_https", lambda _: json.dumps({"title": title}))
    package_names._checked(row, {})  # pyright: ignore[reportPrivateUsage]
    assert (row["advisories"], row.get("package_status")) == (advisories, status)


@pytest.mark.parametrize(
    ("package", "shown"),
    [("MIT OR Apache-2.0", "MIT OR Apache-2.0"), ("MIT AND Apache-2.0", ""), ("MIT OR ISC", "")],
)
def test_a_choice_of_licenses_is_shown_whole(package, shown):
    proven = [{"manager": "cargo", "name": "a", "confirmed_by": "manifest"}]
    row = factories.candidate("o/a", license="Apache-2.0", package_license=package, packages=proven)
    assert own_registry_match._package_license(row) == shown  # pyright: ignore[reportPrivateUsage]


def test_a_formula_without_a_repository_has_its_package_and_its_deprecation():
    entry = {"name": "dupseek", "desc": "finds duplicates", "homepage": "https://x.example"}
    old = {**entry, "deprecated": True}
    records = brew_search.brew_records([old], [], {}, lambda _: None)
    row = brew_search.brew_candidate(records[0], 1)
    assert row["packages"][0]["name"] == "dupseek" and row["package_status"] == "deprecated"


def test_a_program_learns_that_a_package_may_be_one_part():
    part = {"manager": "npm", "name": "@mui/x-license", "confirmed_by": "attestation"}
    whole = {"manager": "npm", "name": "a", "confirmed_by": "manifest"}
    marked = ownership.mark_parts([part, whole], "o/a")
    assert [package.get("one_of_several") for package in marked] == [True, None]


def test_the_total_of_the_crate_replaces_the_month_of_another_crate(monkeypatch):
    row = factories.candidate("o/a", stars=5, monthly_downloads=943)
    monkeypatch.setattr(ecosystems, "_package_facts", lambda _: {"total_downloads": 1_000_000})
    monkeypatch.setattr(ecosystems, "_awesome_count", lambda _: None)
    ecosystems.add_package_facts([row], {})
    assert (row["monthly_downloads"], row["total_downloads"]) == (None, 1_000_000)


def test_the_use_is_that_of_the_package_called_like_the_repository(monkeypatch):
    """react-day-picker: the README installs `@daypicker/react`, which hardly anybody uses yet."""
    row = factories.candidate(
        "o/picker", package=("picker", "9.0.0"), monthly_downloads=900, dependents=60
    )
    monkeypatch.setattr(ecosystems, "facts_of", lambda *_: pytest.fail("not asked"))
    item = ownership.Stated("npm", "@new/picker-react", "readme")
    package_names._renew(row, item, {})  # pyright: ignore[reportPrivateUsage]
    assert (row["monthly_downloads"], row["dependents"]) == (900, 60)


@pytest.mark.parametrize("package", [{"confirmed_by": None}, {"outdated": "2023-10-15"}])
def test_the_license_of_a_strange_or_old_package_is_not_the_tools(package):
    listed = [{"manager": "go", "name": "a", "confirmed_by": "manifest", **package}]
    row = factories.candidate(
        "o/a", license="NOASSERTION", package_license="MPL-2.0", packages=listed
    )
    assert not own_registry_match._package_license(row)  # pyright: ignore[reportPrivateUsage]


def _npm_row(package, downloads):
    links = {"links": {"repository": "https://github.com/acme/tool"}}
    found = {"package": {"name": package, **links}, "downloads": {"monthly": downloads}}
    return package_records.npm_candidate(found, lambda _: "acme/tool")


@pytest.mark.parametrize(
    ("package", "shown"),
    [
        ("stranger-tool", "0 dependents"),
        ("tool", "3,000,000/month · 0 dependents (downloads counted for npm tool)"),
    ],
)
def test_downloads_of_a_package_that_only_names_the_repository_are_not_its_use(
    monkeypatch, package, shown
):
    row = _npm_row(package, 3_000_000) | {"stars": 12}
    go = {"package": ("github.com/acme/tool", "v1"), "dependents": 0, "ecosystem": "go"}
    monkeypatch.setattr(ecosystems, "_package_facts", lambda _: go | {"monthly_downloads": None})
    monkeypatch.setattr(ecosystems, "_awesome_count", lambda _: None)
    ecosystems.add_package_facts([row], {})
    row["packages"] = [
        {"manager": "go", "name": "github.com/acme/tool", "confirmed_by": "manifest"}
    ]
    assert render.usage(row) == shown


def test_counts_of_another_registry_go_when_the_project_has_a_proven_package(monkeypatch):
    row = _npm_row("stranger-tool", 3_000_000)
    monkeypatch.setattr(ecosystems, "facts_of", lambda *_: {})
    monkeypatch.setattr(package_names, "_downloads", lambda _: 40)
    package_names._renew(row, ownership.Stated("pypi", "tool", "manifest"), {})
    assert (row["monthly_downloads"], row["downloads_of"]) == (40, "tool")
    assert (row["ecosystem"], row["package"][0]) == ("pypi", "tool")


def test_a_merge_takes_counts_only_with_their_package():
    cargo = {"ecosystem": "cargo", "package": ("tool", None)}
    kept = factories.candidate("acme/tool", monthly_downloads=5, **cargo)
    candidate_rows.fill(kept, _npm_row("stranger-tool", 9))
    assert (kept["monthly_downloads"], kept["package"][0]) == (5, "tool")
    empty = factories.candidate("acme/tool", monthly_downloads=None, **cargo)
    candidate_rows.fill(empty, _npm_row("tool-js", 9))
    assert (empty["monthly_downloads"], empty["ecosystem"], empty["package"][0]) == (
        9,
        "npm",
        "tool-js",
    )


def test_the_registry_count_of_three_months_is_a_third(monkeypatch):
    answer = json.dumps({"crate": {"recent_downloads": 300}})
    monkeypatch.setattr(package_names.remote_search, "read_https", lambda _: answer)
    assert package_names._downloads(ownership.Stated("cargo", "midly", "manifest")) == 100


def _formula(name, installs, deprecated=False):
    return brew_search.BrewRecord(
        name, "logs", "grafana/loki", installs, "formula", None, "", deprecated
    )


def test_the_installs_and_state_are_those_of_the_formula_that_is_named(monkeypatch):
    records = [_formula("logcli", 1694), _formula("loki", 226, deprecated=True)]
    monkeypatch.setattr(homebrew, "brew_index", lambda: (records, None))
    formula = homebrew.repo_formulas()["grafana/loki"]
    row = brew_search.brew_candidate(records[0], 1)
    packages = package_names._with_formula(row, formula, [])
    assert [package["name"] for package in packages] == ["loki"]
    assert (row["brew_installs"], row["package_status"]) == (226, "deprecated")
    npm = {"manager": "npm", "name": "loki", "confirmed_by": "manifest"}
    assert package_names._with_formula(factories.candidate("grafana/loki"), formula, [npm]) == [npm]


def test_npm_installs_the_preview_that_its_tag_names(monkeypatch):
    versions = [
        {"versionKey": {"version": "6.1.0"}, "publishedAt": "2019-04-03"},
        {"versionKey": {"version": "7.0.0-beta.64"}, "publishedAt": "2026", "isDefault": True},
    ]

    def package(system, name, version=None):
        return {"version": version} if version else {"versions": versions}

    monkeypatch.setattr(deps_dev, "_package", package)
    monkeypatch.setattr(deps_dev, "_of_pypi", lambda _: {})
    first = {"firstPublishedAt": "2019-04-03"}
    assert deps_dev.latest("npm", "react-data-grid") == {"version": "7.0.0-beta.64"} | first
    assert deps_dev.latest("pypi", "x") == {"version": "6.1.0"} | first


def test_the_vulnerabilities_of_every_named_package_count(monkeypatch):
    def latest(system, name):
        advisories = [{"id": "GHSA-bad"}] if system == "npm" else []
        version = {"system": system, "name": name, "version": "1.0"}
        project = {"projectKey": {"id": "github.com/acme/tool"}}
        return {"relatedProjects": [project], "versionKey": version, "advisoryKeys": advisories}

    monkeypatch.setattr(deps_dev, "latest", latest)
    readme = "```sh\npip install tool\n```\n```sh\nnpm install tool\n```"
    monkeypatch.setattr(package_names.package_claims, "readme_of", lambda _: readme)
    use = {"package": ("tool", "1.0"), "monthly_downloads": 5}
    row = factories.candidate("acme/tool", language="Python", ecosystem="pypi", **use)
    packages, _ = package_names._registered(row, {})
    assert {package["manager"] for package in packages} == {"pypi", "npm"}
    assert (row["advisories"], row["advisories_of"]) == (["GHSA-bad"], "npm tool 1.0")


def test_packages_of_two_registries_stay_apart_between_queries():
    npm = package_records.npm_candidate({"package": {"name": "slugify"}}, lambda _: None)
    crate = {"name": "slugify", "recent_downloads": 90_000}
    cargo = package_records.crate_candidate(crate, lambda _: None)
    rows = ranking.fuse([npm], [[cargo]], [])
    assert [(row["ecosystem"], row["monthly_downloads"]) for row in rows] == [("npm", None)]


def test_one_malformed_package_drops_only_itself(monkeypatch):
    good, odd = {"package": {"name": "ok"}}, {"package": {"description": "no name"}}
    answers = iter([[good, odd], [odd]])
    monkeypatch.setattr(
        remote_search, "read_https", lambda _: json.dumps({"objects": next(answers)})
    )
    assert [row["name"] for row in remote_search.search_packages("job queue", "npm")] == ["ok"]
    with pytest.raises(KeyError):
        remote_search.search_packages("job queue", "npm")


def test_a_renamed_row_takes_the_counts_with_their_owner(monkeypatch):
    old = factories.candidate(
        "a/old", downloads_of="npm old", monthly_downloads=900, ecosystem="go"
    )
    new = factories.candidate("a/new", monthly_downloads=70, ecosystem="npm", package=("new", None))
    monkeypatch.setattr(enrich, "_live", lambda _: factories.candidate("a/new"))
    (row,) = enrich._renewed_rows([old, new], {"a/old", "a/new"}, set())
    assert row["monthly_downloads"] == 70 and "downloads_of" not in row


def test_a_package_that_is_only_run_once_stands_after_the_installed_ones():
    readme = (
        "```\nnpx @b/cli run x\n```\n```\nnpm install @b/api @b/express\n```\n```\nnpm exec b\n```"
    )
    names = [name for _, name in package_mentions.readme_names(readme)]
    assert names == ["@b/api", "@b/express", "@b/cli", "b"]


def test_the_short_form_of_a_repository_names_it_unsigned():
    link = {"label": "SOURCE_REPO", "url": "github:Mgcrea/prisma-queue"}
    assert ownership.origins({"links": [link]}) == {"mgcrea/prisma-queue": False}
    assert ownership.origins({"links": [link | {"label": "HOMEPAGE"}]}) == {}


def test_a_stated_package_without_a_word_of_its_origin_is_named_unconfirmed(monkeypatch):
    project = {"projectKey": {"id": "github.com/acme/tool"}}
    records = {"cargo": {"relatedProjects": [project]}, "pypi": {"publishedAt": "2026-07-09"}}
    monkeypatch.setattr(deps_dev, "latest", lambda system, _: records.get(system, {}))
    readme = "```\ncargo install tool\n```\n```\nuv add tool\n```"
    monkeypatch.setattr(package_names.package_claims, "readme_of", lambda _: readme)
    monkeypatch.setattr(package_names, "_renew", lambda *_: None)
    packages, _ = package_names._registered(factories.candidate("acme/tool"), {})
    assert [(p["manager"], p["confirmed_by"]) for p in packages] == [
        ("cargo", "readme"),
        ("pypi", None),
    ]


def test_a_warning_anywhere_leaves_only_strong_proof(monkeypatch):
    def record(kind):
        project = {"projectKey": {"id": "github.com/acme/widget"}, "relationProvenance": kind}
        return {"relatedProjects": [project]}

    readme = "We are not on PyPI.\n\n```sh\npip install widget\n```"
    monkeypatch.setattr(package_names.package_claims, "readme_of", lambda _: readme)
    monkeypatch.setattr(package_names, "_renew", lambda *_: None)

    def confirmed(kind, manifests):
        monkeypatch.setattr(deps_dev, "latest", lambda *_: record(kind))
        reads = package_names.package_claims.Reads()
        found = package_names._confirmed(
            factories.candidate("acme/widget"), manifests, readme, reads
        )
        return [item.source for item, _ in found.values()]

    assert confirmed("UNVERIFIED_METADATA", {}) == []
    assert confirmed("PYPI_PUBLISH_ATTESTATION", {}) == ["readme"]
    manifest = {"pyproject.toml": '[project]\nname = "widget"\n'}
    assert confirmed("UNVERIFIED_METADATA", manifest) == []
    readme = "`pip install widget`"
    assert confirmed("UNVERIFIED_METADATA", manifest) == ["manifest"]


@pytest.mark.parametrize(
    ("kind", "first", "created", "confirmed"),
    [
        ("UNVERIFIED_METADATA", 5, 900, None),  # a free name taken lately, or a late first release
        ("PYPI_PUBLISH_ATTESTATION", 5, 900, "readme"),
        ("UNVERIFIED_METADATA", 5, 40, "readme"),  # a young project with its package
        ("UNVERIFIED_METADATA", 400, 900, "readme"),
    ],
)
def test_an_unsigned_package_that_came_long_after_the_repository_is_not_confirmed(
    kind, first, created, confirmed
):
    today = datetime.now(UTC).date()
    row = factories.candidate("acme/widget", created=str(today - timedelta(days=created)))
    project = {"projectKey": {"id": "github.com/acme/widget"}, "relationProvenance": kind}
    record = {"relatedProjects": [project]}
    record["firstPublishedAt"] = f"{today - timedelta(days=first)}T00:00:00Z"
    package = package_names.package_claims.package_row(row, record, "pypi", "widget", "readme")
    is_signed = kind != "UNVERIFIED_METADATA"
    assert (package["confirmed_by"], package["signed"]) == (confirmed, is_signed)
    row["packages"] = [package]
    warned = ownership.young(row, today)
    assert bool(warned) == (first == 5)  # a signed one too: nobody knows this project


@pytest.mark.parametrize(
    ("name", "use", "first", "expected"),
    [
        ("swiper", ("swiper", 10_000_000), "2014-12-10", True),
        ("@swiper/core", ("@swiper/utilities", 10_000_000), "2021-01-02", True),
        ("swiper", ("swiper", 5_000), "2014-12-10", False),
        ("swiper", ("swiper", 10_000_000), "", False),
        ("swiper", ("swiper-angular", 10_000_000), "2014-12-10", False),  # another one's use
        ("swiper-pro", ("swiper-pro", 10_000_000), "2014-12-10", False),
    ],
)
def test_the_long_used_package_of_the_same_name_is_established(name, use, first, expected):
    row = factories.candidate("o/swiper", package=(use[0], "1"), monthly_downloads=use[1])
    record = {"firstPublishedAt": first}
    assert package_names.package_claims._is_established(row, name, record) is expected


def test_a_reserved_name_without_content_is_no_package(monkeypatch):
    versions = [{"versionKey": {"version": "0.0.0"}, "isDefault": True}]
    monkeypatch.setattr(deps_dev, "_package", lambda *_: {"versions": versions})
    assert deps_dev.latest("pypi", "inkstitch") == {}


def test_the_other_registries_give_the_first_date_too():
    assert registry_records._first(["2020-01-02", None, "2019-05-01"]) == {
        "firstPublishedAt": "2019-05-01"
    }
    assert registry_records._first([None]) == {}


def test_a_package_signed_by_another_owner_is_not_this_repositorys():
    def record(signed):
        return {
            "relatedProjects": [
                {
                    "projectKey": {"id": "github.com/a/w"},
                    "relationProvenance": "UNVERIFIED_METADATA",
                },
                {
                    "projectKey": {"id": f"github.com/{signed}"},
                    "relationProvenance": "PYPI_ATTESTATION",
                },
            ]
        }

    reads = package_names.package_claims.Reads()
    named = package_names.package_claims.names_repository
    assert named(record("evil/w"), "a/w", reads) is None
    assert named(record("a/w-release"), "a/w", reads) is False


def test_the_time_of_a_look_is_no_release_date():
    empty = {"latest_release_published_at": "2026-12-06T00:00:00Z", "latest_release_number": None}
    assert package_records.package_summary([empty])["last_release"] == "?"
    real = empty | {"latest_release_number": "1.0"}
    assert package_records.package_summary([real])["last_release"] == "2026-12-06"


def test_pypi_itself_is_asked_for_the_links_that_deps_dev_lacks(monkeypatch):
    page = {
        "info": {"project_urls": {"Homepage": "https://github.com/o/box"}, "home_page": None},
        "urls": [{"upload_time_iso_8601": "2026-12-19T08:00:00Z"}],
    }
    versions = [{"versionKey": {"version": "0.8.7"}, "isDefault": True}]
    monkeypatch.setattr(
        deps_dev, "_package", lambda _s, _n, v=None: {"version": v} if v else {"versions": versions}
    )
    monkeypatch.setattr(deps_dev.remote_search, "read_https", lambda _: json.dumps(page))
    record = deps_dev.latest("pypi", "box")
    assert ownership.origins(record) == {"o/box": False}  # named, not signed
    assert record["publishedAt"] == "2026-12-19T08:00:00Z"

    def fail(_):
        raise net_errors.Unavailable("timeout")

    monkeypatch.setattr(deps_dev.remote_search, "read_https", fail)
    assert ownership.origins(deps_dev.latest("pypi", "box")) == {}


def test_a_sponsors_link_alone_is_no_word_about_the_source(monkeypatch):
    """deps.dev names only the sponsors page of asyncio-redis-rate-limit; PyPI names the project."""
    sponsors = {"links": [{"label": "SOURCE_REPO", "url": "https://github.com/sponsors/o"}]}
    versions = [{"versionKey": {"version": "1.1.0"}, "isDefault": True}]
    monkeypatch.setattr(
        deps_dev, "_package", lambda _s, _n, v=None: dict(sponsors) if v else {"versions": versions}
    )
    page = {"info": {"project_urls": {"Homepage": "https://github.com/o/limit"}}, "urls": []}
    monkeypatch.setattr(deps_dev.remote_search, "read_https", lambda _: json.dumps(page))
    assert ownership.origins(deps_dev.latest("pypi", "limit")) == {"o/limit": False}


def test_the_record_of_a_package_does_not_hide_a_license_file_with_terms_of_its_own():
    package = {"manager": "pypi", "name": "a", "confirmed_by": "manifest"}
    row = factories.candidate(
        "o/a", license="NOASSERTION", packages=[package], package_license="Apache-2.0"
    )
    assert own_registry_match._package_license(row) == "Apache-2.0"
    assert own_registry_match._package_license(row | {"odd_license": True}) == ""


def test_go_get_needs_the_path_of_go_mod(monkeypatch):
    wrong = {
        "manager": "go",
        "name": "github.com/modernc-org/sqlite",
        "confirmed_by": "attestation",
    }
    row = factories.candidate("modernc-org/sqlite", dependents=0)
    reads = package_claims.Reads()
    monkeypatch.setattr(reads, "record", lambda *_: {"versionKey": {"version": "v1.64.0"}})
    path = package_names._with_own_path
    found = path(row, [wrong], {"go.mod": "module modernc.org/sqlite\n\ngo 1.26\n"}, reads)
    assert found == [
        {"manager": "go", "name": "modernc.org/sqlite", "confirmed_by": None, "one_sided": True}
    ]
    assert row["dependents"] is None
    same = {"go.mod": "module github.com/modernc-org/sqlite/v2\n"}
    assert path(row, [wrong], same, reads) == [wrong] == path(row, [wrong], {}, reads)
