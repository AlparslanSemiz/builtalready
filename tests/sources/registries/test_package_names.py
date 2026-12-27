"""The package of a candidate: the repository names it, the registry confirms it (no network)."""

import json
from datetime import date
from pathlib import Path

import pytest

from builtalready.core import quality
from builtalready.core.failures import Side
from builtalready.core.install import brew_search, ownership
from builtalready.core.install.brew_search import BrewRecord
from builtalready.core.install.registries import REGISTRIES
from builtalready.core.judgment import verdict
from builtalready.core.view import render
from builtalready.infra import net
from builtalready.infra.net import Http, Unavailable
from builtalready.search import last_order
from builtalready.sources import remote_search
from builtalready.sources.github import github_batch, github_files
from builtalready.sources.registries import (
    deps_dev,
    ecosystems,
    homebrew,
    package_claims,
    package_names,
)
from tests import factories

DEPS = "https://api.deps.dev/v3/systems"
NPM_DOWNLOADS = "https://api.npmjs.org/downloads/point/last-month/a"
RECORDED = Path(__file__).parents[2] / "data" / "registries" / "hex_pub.json"
HEX_PUB = json.loads(RECORDED.read_text(encoding="utf-8"))  # trimmed answers of hex.pm and pub.dev
TODAY = date(2026, 12, 18)
MIX = "def project do\n  [\n    app: :{},\n    version: @version,"  # as `mix new` writes it


def _candidate(**extra):
    return {"name": "o/a", "stars": 900, "last_release": "?", "license": "MIT"} | extra


def _registry(origins, kind="UNVERIFIED_METADATA", advisories=()):
    """deps.dev answers for packages: {"npm/a": "o/a"} (version 1.0.0 of each)."""
    pages = {}
    for key, repo in origins.items():
        system, name = key.split("/", 1)
        base = f"{DEPS}/{system}/packages/{name.replace('@', '%40').replace('/', '%2F')}"
        version = {"versionKey": {"version": "1.0.0"}, "isDefault": True}
        pages[base] = {"versions": [version]}
        pages[f"{base}/versions/1.0.0"] = {
            "publishedAt": "2026-12-01T10:00:00Z",
            "advisoryKeys": [{"id": entry} for entry in advisories],
            "relatedProjects": [
                {"projectKey": {"id": f"github.com/{repo}"}, "relationProvenance": kind}
            ],
        }
    return pages


@pytest.fixture
def world(monkeypatch):
    """`world(manifests, readme, pages)`: what GitHub and the registries answer."""

    def install(manifests, readme, pages, brew=()):
        def read(url):
            if url not in pages:
                raise Unavailable("404", None, Http(404))
            return json.dumps(pages[url])

        monkeypatch.setattr(remote_search, "read_https", read)
        monkeypatch.setattr(remote_search, "read_github", lambda *_, **__: readme)
        monkeypatch.setattr(
            github_files, "read_files", lambda names, _: dict.fromkeys(names, manifests)
        )
        monkeypatch.setattr(
            homebrew, "brew_index", lambda: ([BrewRecord(*record) for record in brew], None)
        )

    return install


def _pub(repository):
    """A pub.dev answer whose latest version names `repository`."""
    return {"latest": {"version": "1.0.0", "pubspec": {"repository": repository}}}


def _hex(link, released=True):
    """A hex.pm answer whose latest version 1.0.0 links `link` (and has no release if not
    `released`)."""
    releases = [{"version": "1.0.0"}] if released else []
    return {
        "latest_stable_version": "1.0.0",
        "releases": releases,
        "meta": {"links": {"GitHub": link}},
    }


def _run(candidate):
    notes: dict[str, str] = {}
    package_names.add([candidate], notes)
    return _proofs(candidate), notes


def _proofs(candidate):
    """The packages without their age and signature (tested in test_registry_notices.py)."""
    return factories.without_facts(candidate.get("packages"))


def test_the_repository_names_the_package_not_the_most_downloaded_part(world):
    world({}, "pip install tool", _registry({"pypi/tool": "o/a", "cargo/tool_part": "o/a"}))
    one = _candidate(package=("tool_part", "1.0.0"), ecosystem="cargo")
    assert _run(one) == ([{"manager": "pypi", "name": "tool", "confirmed_by": "readme"}], {})
    assert one["last_release"] == "2026-12-01"
    side = {"package": ("tool_part", "1.0.0"), "ecosystem": "cargo", "last_release": "2026-12-18"}
    one, released = _candidate(**side), _candidate(**side, github_release="2026-12-15")
    for candidate in (one, released):
        _run(candidate)  # the confirmed package replaces the side package's date
    assert (one["last_release"], released["last_release"]) == ("2026-12-01", "2026-12-15")


def test_the_command_of_the_readme_goes_before_the_manifest_of_a_part(world):
    """The root manifest of docling is that of `docling-slim`; its README installs `docling`."""
    manifest = {"pyproject.toml": '[project]\nname = "tool-slim"'}
    world(
        manifest, "pip install tool", _registry({"pypi/tool": "o/tool", "pypi/tool-slim": "o/tool"})
    )
    row = {"manager": "pypi", "name": "tool", "confirmed_by": "readme"}
    assert _run(_candidate(name="o/tool"))[0] == [row]
    same = {"pyproject.toml": '[project]\nname = "Tool"'}
    world(same, "pip install tool", _registry({"pypi/Tool": "o/tool"}))
    assert _run(_candidate(name="o/tool"))[0] == [
        {"manager": "pypi", "name": "Tool", "confirmed_by": "manifest"}
    ]


def test_a_tool_in_another_language_is_found_on_npm_and_pypi_by_its_name(world):
    """Pagefind is written in Rust; its npm and PyPI packages have a signed origin."""
    pages = _registry({"cargo/a": "o/a"}) | _registry({"npm/a": "o/a"}, "SLSA_ATTESTATION")
    world({}, "", pages | _registry({"pypi/a": "x/other"}))
    assert _run(_candidate(language="Rust"))[0] == [
        {"manager": "npm", "name": "a", "confirmed_by": "attestation"},
        {"manager": "cargo", "name": "a", "confirmed_by": None},
    ]
    assert _run(_candidate())[0] is None  # no language: a list, nothing is asked


def test_a_package_that_the_project_left_behind_is_marked_and_gives_no_facts(world):
    """uptime-kuma: a test version of 2023 on npm with a known vulnerability; the releases are
    container images."""
    manifest = {"package.json": '{"name": "a"}'}
    world(manifest, "", _registry({"npm/a": "o/a"}, advisories=["GHSA-1"]))
    one = _candidate(github_release="2028-01-01", monthly_downloads=464, dependents=0)
    row = {"manager": "npm", "name": "a", "confirmed_by": "manifest", "outdated": "2026-12-01"}
    assert _run(one)[0] == [row]
    assert not one.get("advisories") and one["monthly_downloads"] is one["dependents"] is None
    assert ownership.names(one) == [
        "a (npm, its own manifest, unsigned, OUTDATED: last release 2026-12-01)"
    ]
    near = _candidate(github_release="2027-06-01", monthly_downloads=464)
    _run(near)
    assert near["advisories"] == ["GHSA-1"] and near["monthly_downloads"] == 464


def test_a_package_in_the_readme_that_belongs_to_another_repository_is_not_the_tool(world):
    world({}, "npm install react @o/a", _registry({"npm/react": "f/react", "npm/@o/a": "o/a"}))
    assert _run(_candidate())[0] == [{"manager": "npm", "name": "@o/a", "confirmed_by": "readme"}]


def test_a_package_that_only_claims_the_repository_stays_unconfirmed(world):
    world({}, "Build it from source.", _registry({"npm/a": "o/a"}))
    one = _candidate(package=("a", "1.0.0"), ecosystem="npm")
    assert _run(one)[0] == [{"manager": "npm", "name": "a", "confirmed_by": None}]


def test_a_signed_origin_confirms_a_package_the_repository_does_not_name(world):
    world({}, "", _registry({"npm/a": "o/a"}, "SLSA_ATTESTATION"))
    one = _candidate(package=("a", "1.0.0"), ecosystem="npm")
    assert _run(one)[0] == [{"manager": "npm", "name": "a", "confirmed_by": "attestation"}]


def test_the_package_with_the_name_of_the_repository_goes_before_its_most_downloaded_part(world):
    world(
        {},
        "",
        _registry({"npm/next": "o/next.js", "npm/@next/env": "o/next.js"}, "SLSA_ATTESTATION"),
    )
    one = _candidate(name="o/next.js", package=("@next/env", "1.0.0"), ecosystem="npm")
    assert [package["name"] for package in _run(one)[0] or []] == ["next"]


def test_the_newest_stable_version_is_read_when_the_default_is_a_preview(world):
    pages = _registry({"pypi/a": "o/a"})
    base = f"{DEPS}/pypi/packages/a"
    pages[base]["versions"] = [
        {"versionKey": {"version": "0.9"}, "publishedAt": "2025-01-01"},
        {"versionKey": {"version": "1.0.0"}, "publishedAt": "2026-01-01"},
        {"versionKey": {"version": "2.0.0.dev6"}, "publishedAt": "2026-06-01", "isDefault": True},
    ]
    world({"pyproject.toml": '[project]\nname = "a"'}, "", pages)
    assert _run(_candidate())[0] == [{"manager": "pypi", "name": "a", "confirmed_by": "manifest"}]


@pytest.mark.parametrize(
    ("system", "version", "preview"),
    [
        ("maven", "33.8.0-jre", False),
        ("maven", "42.7.4.jre8", False),
        ("maven", "6.5.0.Final", False),
        ("maven", "0.9.0-incubating", False),
        ("maven", "1.0.0-RC1", True),
        ("maven", "2.4.0-Beta2", True),
        ("maven", "7.0.0-M3", True),
        ("maven", "2.10.0.pr1", True),
        ("maven", "1.0-SNAPSHOT", True),
        ("maven", "2.0-a1", True),
        ("maven", "2.0-b1", True),
        ("maven", "2.0.0-m2", True),
        ("maven", "5.0.0.Beta1", True),
        ("maven", "5.0.0-CR1", True),
        ("maven", "33.8.0-android", False),
        ("maven", "2.7.18.RELEASE", False),
        ("maven", "1.0.0-GA", False),
        ("maven", "9.4-1201-jdbc41", False),
        ("npm", "1.0.0", False),
        ("npm", "1.0.0-beta.1", True),
        ("npm", "19.0.0-0a1b2c3d", True),  # a hyphen always means a preview in semantic versions
        ("cargo", "0.3.1+zstd-1.5.7", False),  # except in the build metadata
        ("pypi", "1.0rc1", True),
        ("pypi", "2.0.0.dev1", True),
        ("pypi", "3.0a2", True),
        ("pypi", "1.0.post1", False),
        ("rubygems", "8.0.0.beta1", True),
        ("go", "v1.2.3", False),
        ("go", "v2.0.0+incompatible", False),
        ("go", "v1.2.3-0.20240101000000-abcdef123456", True),
        ("nuget", "9.0.0-preview.3", True),
    ],
)
def test_which_versions_are_previews(system, version, preview):
    assert deps_dev.is_preview(system, version) is preview


def test_a_maven_version_with_a_platform_suffix_is_the_latest_one(world):
    """guava: 33.8.0-jre is the default version; 23.0 of 2017 was shown, with its warnings."""
    name = "com.google.guava:guava"
    base = f"{DEPS}/maven/packages/com.google.guava%3Aguava"
    pages = _registry({f"maven/{name}": "google/guava"}, advisories=["GHSA-old"])
    pages[f"{base}/versions/23.0"] = pages.pop(base.replace("%3A", ":") + "/versions/1.0.0")
    pages[f"{base}/versions/33.8.0-jre"] = pages[f"{base}/versions/23.0"] | {
        "publishedAt": "2026-11-02T18:06:38Z",
        "advisoryKeys": [],
    }
    pages[base] = {
        "versions": [
            {"versionKey": {"version": "23.0"}, "publishedAt": "2017-08-04"},
            {"versionKey": {"version": "33.8.0-jre"}, "publishedAt": "2026-11", "isDefault": True},
        ]
    }
    readme = "<groupId>com.google.guava</groupId>\n<artifactId>guava</artifactId>"
    world({}, readme, pages)
    row = _candidate(name="google/guava")
    assert _run(row)[0] == [{"manager": "maven", "name": name, "confirmed_by": "readme"}]
    assert (row["last_release"], row["advisories"]) == ("2026-11-02", [])


def test_manifests_that_github_did_not_give_are_a_note(world, monkeypatch, tmp_path):
    world({}, "pip install a", _registry({"pypi/a": "o/a"}))
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(github_files, "read_files", lambda *_: {"o/b": {}})
    monkeypatch.setattr(github_batch, "prefetch_readmes", lambda _: None)
    notes: dict[str, str] = {}
    rows = [_candidate(), _candidate(name="o/b")]
    package_names.add(rows, notes)
    assert notes[Side("packages", "manifests")] == "not read, GitHub gave no answer: o/a"
    assert rows[0]["packages"][0]["name"] == "a"  # the README still names it


def test_homebrew_gives_its_most_installed_formula(world):
    brew = [["a", "", "O/A", 9, "formula", None], ["a@1", "", "o/a", 1, "formula", None]]
    world({}, "", {}, brew)
    assert _run(_candidate())[0] == [{"manager": "brew", "name": "a", "confirmed_by": "homebrew"}]


@pytest.mark.parametrize(
    ("repo", "brew", "shown"),
    [
        # the server, not the more installed client; the program, not the library others need
        ("grafana/loki", [("logcli", 1694, "formula"), ("loki", 226, "formula")], "loki"),
        ("nghttp2/nghttp2", [("libnghttp2", 201341, "formula"), ("nghttp2", 4709, "formula")],
         "nghttp2"),
        # nothing has the repository's name: the most installed one, as before
        ("o/a", [("a-cli", 5, "formula"), ("a-gui", 9, "formula")], "a-gui"),
        # a formula does not displace a more installed cask (this formula is for Linux only)
        ("libfuse/sshfs", [("sshfs-mac", 619, "cask"), ("sshfs", 58, "formula")], "sshfs-mac"),
        # each kind offers its best one first: the cask is more installed than the formula `a`
        ("o/a", [("a-client", 100, "formula"), ("a", 1, "formula"), ("a-desktop", 50, "cask")],
         "a-desktop"),
        # nor a cask a more installed formula (this cask is disabled)
        ("elfmz/far2l", [("far2l-tty", 55, "formula"), ("far2l", 1, "cask")], "far2l-tty"),
    ],
)  # fmt: skip
def test_the_formula_with_the_name_of_the_repository_is_shown(world, repo, brew, shown):
    world({}, "", {}, [[name, "", repo, count, kind, None] for name, count, kind in brew])
    row = _candidate(name=repo)
    _run(row)
    assert [package["name"] for package in row["packages"]] == [shown]


def _formula_row(name, installs):
    """The row of a formula without a GitHub repository, as the Homebrew source names it."""
    record = BrewRecord(name, "Architecture tool", None, installs, "formula", f"npm:{name}")
    return brew_search.brew_candidate(record, 1) | {"sources": ["homebrew"]}


def test_a_formula_built_from_the_confirmed_package_is_the_same_tool_and_its_row_leaves(world):
    """likec4/likec4 at place 2 and the formula `likec4` (homepage likec4.dev, built from the npm
    tarball) at place 3 were one tool shown twice. A less installed formula of the same package
    (`likec4@1`, first here) leaves too; the row shows the most installed one and its installs."""
    brew = [["likec4", "", None, 70, "formula", "npm:likec4"],
            ["likec4@1", "", None, 3, "formula", "npm:likec4"]]  # fmt: skip
    world({"package.json": '{"name": "likec4"}'}, "", _registry({"npm/likec4": "o/a"}), brew)
    first, repo = _candidate(name="x/first", sources=["s"]), _candidate(sources=["github-search"])
    older, formula = _formula_row("likec4@1", 3), _formula_row("likec4", 70)
    rows = [older, first, repo, formula, _candidate(name="x/last", sources=["s"])]
    package_names.add(rows, {})
    result = {"candidates": rows, "unavailable": {}}
    last_order.apply(result, depsdev=False)  # the last step of a quick search
    assert [row["name"] for row in result["candidates"]] == ["x/first", "o/a", "x/last"]
    assert repo["packages"][0] == {"manager": "brew", "name": "likec4", "confirmed_by": "homebrew"}
    assert (repo["brew_installs"], repo["packaged_in"]) == (70, ["brew formula"])
    assert repo["sources"] == ["github-search", "homebrew"]


def test_a_formula_of_the_same_name_without_that_confirmed_package_stays_its_own_row(world):
    """A namesake: the package of the same name only claims the repository, so it is no evidence."""
    world({}, "Build it from source.", _registry({"npm/a": "o/a"}),
          [["a", "", None, 9, "formula", "npm:a"]])  # fmt: skip
    rows = [_candidate(package=("a", "1.0.0"), ecosystem="npm", sources=[]), _formula_row("a", 9)]
    package_names.add(rows, {})
    result = {"candidates": rows, "unavailable": {}}
    last_order.apply(result, depsdev=False)
    assert [row["name"] for row in result["candidates"]] == ["o/a", "a"]


def _on_gitlab(owner, before):
    """npm's `a`: version 1.0.0 names `owner/a` on GitLab, the older 0.1.0 names `before`."""
    pages, base = _registry({"npm/a": "x/x"}), f"{DEPS}/npm/packages/a"
    newest = {"versionKey": {"version": "1.0.0"}, "publishedAt": "2026-12-01", "isDefault": True}
    older = {"versionKey": {"version": "0.1.0"}, "publishedAt": "2017-12-17"}
    pages[base] = {"versions": [newest, older]}
    for version, project in (("1.0.0", f"gitlab.com/{owner}/a"), ("0.1.0", before)):
        pages[f"{base}/versions/{version}"] = {"relatedProjects": [{"projectKey": {"id": project}}]}
    return pages


def test_a_project_that_moved_to_gitlab_keeps_its_package_and_has_one_row(world):
    """npm's libphonenumber-js names gitlab.com/<same owner>/<same name>: its row stood next to
    the repository, which showed a stranger's old fork as its package."""
    world({"package.json": '{"name": "a"}'}, "", _on_gitlab("O", "github.com/o/a"))
    page = _candidate(name="a", url=f"{brew_search.NPM}/a", stars="?", sources=["npm"])
    repo = _candidate(url="https://github.com/o/a", sources=["github-search"], dependents=1)
    rows = [page, repo]
    package_names.add(rows, {})
    result = {"candidates": rows, "unavailable": {}}
    last_order.apply(result, depsdev=False)
    assert result["candidates"] == [repo]
    assert _proofs(repo) == [{"manager": "npm", "name": "a", "confirmed_by": "manifest"}]
    assert (repo["sources"], repo["dependents"]) == (["github-search", "npm"], None)


@pytest.mark.parametrize(
    ("owner", "before"),
    [("someone-else", "github.com/someone-else/a"),  # a fork of the project
     ("o", "gitlab.com/o/a")],  # a stranger took the owner's name on GitHub: no version names it
)  # fmt: skip
def test_a_copy_does_not_get_the_package_of_the_project_on_gitlab(world, owner, before):
    world({"package.json": '{"name": "a"}'}, "", _on_gitlab(owner, before))
    page = _candidate(name="a", url=f"{brew_search.NPM}/a", stars="?", sources=["npm"])
    rows = [page, _candidate(url="https://github.com/o/a", sources=["github-search"], dependents=1)]
    package_names.add(rows, {})
    result = {"candidates": rows, "unavailable": {}}
    last_order.apply(result, depsdev=False)
    assert {row["name"] for row in result["candidates"]} == {"a", "o/a"}  # both rows stay
    assert "packages" not in rows[1]
    assert rows[1]["dependents"] == 1


def test_the_package_step_of_a_judged_search_adds_no_formula_from_a_source_package(world):
    """A judged search reads packages (`scoring.add_scorecard_and_packages`, `judge._risk`) but has
    no last order: there the repository row must not show the formula whose own row stays."""
    world({"package.json": '{"name": "likec4"}'}, "", _registry({"npm/likec4": "o/a"}),
          [["likec4", "", None, 70, "formula", "npm:likec4"]])  # fmt: skip
    repo = _candidate()
    package_names.add([repo], {})
    assert _proofs(repo) == [{"manager": "npm", "name": "likec4", "confirmed_by": "manifest"}]


def test_a_repository_row_that_moves_into_the_first_ten_late_still_takes_its_formula(monkeypatch):
    """It gets its packages only in the last order; the join must see them."""
    small = [_candidate(name=f"x/s{i}", stars=5, sources=["s"], match="yes") for i in range(10)]
    repo = _candidate(sources=["github-search"], match="yes")
    rows = [*small, repo, _formula_row("a", 9) | {"match": "yes"}]

    def add(candidates, _notes):
        for row in candidates:
            row["packages"] = [{"manager": "npm", "name": "a", "confirmed_by": "manifest"}]

    monkeypatch.setattr(package_names, "add", add)
    monkeypatch.setattr(package_names, "built_from", lambda: {"npm:a": ["a"]})
    monkeypatch.setattr(last_order.enrich, "was_read", lambda _: True)
    monkeypatch.setattr(last_order.deps_dev, "score_all", lambda *_: None)
    result = {"candidates": rows, "unavailable": {}}
    last_order.apply(result, depsdev=True)
    assert [row["name"] for row in result["candidates"]][:1] == ["o/a"]
    assert "a" not in [row["name"] for row in result["candidates"]]
    assert repo["packages"][0]["manager"] == "brew"


def test_missing_downloads_come_from_the_registry_itself(world):
    npm = NPM_DOWNLOADS
    world(
        {"package.json": '{"name": "a"}'},
        "",
        _registry({"npm/a": "o/a"}) | {npm: {"downloads": 5000}},
    )
    one = _candidate(dependents=7)
    _run(one)
    assert (one["monthly_downloads"], render.usage(one)) == (5000, "5,000/month · 7 dependents")


def test_a_failing_registry_is_a_note_not_an_error(world, monkeypatch):
    world({"package.json": '{"name": "a"}'}, "", {})

    def down(_url):
        raise Unavailable("HTTP 503", None, Http(503))

    monkeypatch.setattr(remote_search, "read_https", down)
    assert _run(_candidate()) == (None, {Side("packages", "o/a"): "HTTP 503"})


def test_known_vulnerabilities_of_the_confirmed_package_are_a_risk_and_a_quality_note(world):
    world({"package.json": '{"name": "a"}'}, "", _registry({"npm/a": "o/a"}, advisories=["GHSA-1"]))
    one = _candidate()
    _run(one)
    assert one["advisories"] == ["GHSA-1"]
    assert brew_search.advisory_note(one) == ["1 known vulnerability in the latest release"]
    assert brew_search.advisory_note(_candidate()) == []
    risks = verdict.risks(one, date(2026, 12, 17), "Needs care. It requires Redis.")
    assert risks == ["1 known vulnerability in the latest release", "needs Redis"]


def test_a_package_that_only_claims_the_repository_shows_its_vulnerabilities_too(world):
    world({}, "Build it from source.", _registry({"npm/a": "o/a"}, advisories=["GHSA-1"]))
    one = _candidate(package=("a", "1.0.0"), ecosystem="npm")
    assert _run(one)[0] == [{"manager": "npm", "name": "a", "confirmed_by": None}]
    assert one["advisories"] == ["GHSA-1"]


def test_a_named_package_whose_record_links_only_to_a_sponsors_page_is_shown_unconfirmed(world):
    records = _registry({"pypi/a": "sponsors/o"})
    world({"o/a": {"pyproject.toml": '[project]\nname = "a"\n'}}, "pip install a", records)
    one = _candidate()
    named = {"manager": "pypi", "name": "a", "confirmed_by": None, "one_sided": True}
    assert _run(one)[0] == [named]


def test_a_monorepo_gets_its_main_package_not_its_root_or_a_side_package(world):
    """felangel/bloc: the root pubspec.yaml is a foreign package `root`, the README names
    `bloc_lint` before `bloc`; both of these point back into the repository's folders."""
    pages = HEX_PUB | {
        f"https://pub.dev/api/packages/{name}": _pub(
            f"https://github.com/felangel/bloc/tree/master/packages/{name}"
        )
        for name in ("bloc_lint", "angular_bloc")
    }
    readme = "flutter pub add bloc_lint\n[b](https://pub.dev/packages/bloc)"
    world({"pubspec.yaml": "name: root\n"}, readme, pages)
    one = _candidate(name="felangel/bloc", language="Dart")
    assert _run(one) == ([{"manager": "pub", "name": "bloc", "confirmed_by": "readme"}], {})
    assert one["last_release"] == "2026-12-07"


def test_a_pub_package_of_another_repository_with_the_same_prefix_is_not_confirmed(world):
    pages = {"https://pub.dev/api/packages/http": _pub("https://github.com/dart-lang/http2")}
    world({}, "dart pub add http", pages)
    assert _run(_candidate(name="dart-lang/http"))[0] is None
    world({}, "dart pub add http", HEX_PUB)
    one = _candidate(name="dart-lang/http")
    assert _run(one)[0] == [{"manager": "pub", "name": "http", "confirmed_by": "readme"}]
    assert (
        one["monthly_downloads"]
        == HEX_PUB["https://pub.dev/api/packages/http/score"]["downloadCount30Days"]
    )


def test_a_package_that_is_never_published_is_no_manifest_name(world):
    pages = {"https://pub.dev/api/packages/a": _pub("https://github.com/o/a")}
    world({"pubspec.yaml": "name: a\npublish_to: none\n"}, "", pages)
    assert _run(_candidate(language="Dart"))[0] == [
        {"manager": "pub", "name": "a", "confirmed_by": None}
    ]


def test_an_erlang_package_nobody_names_stays_unconfirmed(world):
    """ninenines/cowboy builds with erlang.mk: no manifest or README line names the package."""
    pages = {"https://hex.pm/api/packages/cowboy": _hex("https://github.com/ninenines/cowboy")}
    world({}, "Cowboy is a small, fast and modern HTTP server.", pages)
    one = _candidate(name="ninenines/cowboy", language="Erlang")
    assert _run(one)[0] == [{"manager": "hex", "name": "cowboy", "confirmed_by": None}]


def test_only_a_retired_latest_hex_version_gives_a_quality_note(world):
    world(
        {"mix.exs": MIX.format("oban")}, "", HEX_PUB
    )  # 2.10.0 is retired, the latest 2.24.3 is not
    one = _candidate(name="oban-bg/oban")
    assert _run(one) == ([{"manager": "hex", "name": "oban", "confirmed_by": "manifest"}], {})
    assert (one["last_release"], quality.quality_notes(one, TODAY)) == ("2026-12-14", [])
    retired = json.loads(json.dumps(HEX_PUB))
    retired["https://hex.pm/api/packages/oban"]["retirements"]["2.24.3"] = {"reason": "security"}
    world({"mix.exs": MIX.format("oban")}, "", retired)
    one = _candidate(name="oban-bg/oban")
    _run(one)
    assert quality.quality_notes(one, TODAY) == ["the latest version is retired"]


def test_a_retired_preview_does_not_count_when_the_stable_version_is_fine(world):
    """postgrex: `latest_version` is a retired 1.0.0-rc.1; installers take 0.23.1."""
    world({}, '{:postgrex, "~> 0.23"}', HEX_PUB)
    one = _candidate(name="elixir-ecto/postgrex")
    assert _run(one)[0] == [{"manager": "hex", "name": "postgrex", "confirmed_by": "readme"}]
    assert quality.quality_notes(one, TODAY) == []


def test_a_discontinued_pub_package_gives_a_quality_note(world):
    world({"pubspec.yaml": "name: effective_dart\n"}, "", HEX_PUB)
    one = _candidate(name="tenhobi/effective_dart")
    assert _run(one)[0] == [
        {"manager": "pub", "name": "effective_dart", "confirmed_by": "manifest"}
    ]
    notes = ["no update for 2 years", "the package is discontinued"]  # last release in 2021
    assert quality.quality_notes(one, TODAY) == notes


def test_a_failing_hex_registry_is_one_note(world, monkeypatch):
    world({"mix.exs": MIX.format("a")}, "", {})

    def down(_url):
        raise Unavailable("HTTP 502", None, Http(502))

    monkeypatch.setattr(remote_search, "read_https", down)
    assert _run(_candidate(language="Elixir")) == (
        None,
        {Side("packages", "o/a"): "hex.pm: HTTP 502"},
    )


def test_a_hex_package_without_a_release_is_nothing_to_install(world):
    pages = {"https://hex.pm/api/packages/a": _hex("https://github.com/o/a", released=False)}
    pages["https://hex.pm/api/packages/a"]["latest_stable_version"] = None
    world({"mix.exs": MIX.format("a")}, "", pages)
    assert _run(_candidate())[0] is None
    world(
        {"pubspec.yaml": "name: a\n"},
        "",
        {
            "https://pub.dev/api/packages/a": {
                "latest": _pub("https://github.com/o/a")["latest"] | {"version": None}
            }
        },
    )
    assert _run(_candidate())[0] is None


@pytest.mark.parametrize(
    "broken",
    [{"releases": [None]}, {"releases": "1.0.0"}, {"meta": {"links": ["x"]}}, {"meta": []}],
)
def test_a_malformed_hex_answer_does_not_stop_pub_dev(world, broken):
    pages = {
        "https://hex.pm/api/packages/a": _hex("https://github.com/o/a") | broken,
        "https://pub.dev/api/packages/a": _pub("https://github.com/o/a"),
    }
    world({"mix.exs": MIX.format("a"), "pubspec.yaml": "name: a\n"}, "", pages)
    found, notes = _run(_candidate())
    assert factories.without_facts(found) == [
        {"manager": "pub", "name": "a", "confirmed_by": "manifest"}
    ]
    assert notes[Side("packages", "o/a")].startswith("hex.pm: unexpected answer")  # not silent
    world({"mix.exs": MIX.format("a")}, "", pages)
    _, notes = _run(_candidate())
    assert notes[Side("packages", "o/a")].startswith("hex.pm: unexpected answer")


@pytest.mark.parametrize(
    "broken", [{"packages": {"o/a": [None]}}, {"packages": ["x"]}, {"packages": {"o/a": {}}}]
)
def test_a_malformed_packagist_answer_is_a_note(world, broken):
    world(
        {"composer.json": '{"name": "o/a"}'}, "", {"https://repo.packagist.org/p2/o/a.json": broken}
    )
    _, notes = _run(_candidate())
    assert notes[Side("packages", "o/a")].startswith("packagist.org: unexpected answer")


def test_the_counts_are_those_of_the_package_to_install_also_if_they_are_smaller(
    world, monkeypatch
):
    """remix showed the 45 million downloads of its part `@remix-run/route-pattern`."""
    own = {"monthly_downloads": 300, "dependents": 7, "package": ("a", "1.0.0")}
    monkeypatch.setattr(ecosystems, "facts_of", lambda *_: own)
    world({"package.json": '{"name": "a"}'}, "", _registry({"npm/a": "o/a"}))
    known = {"package": ("a-core", "1.0.0"), "monthly_downloads": 5000, "dependents": 900}
    one = _candidate(ecosystem="npm", **known)
    _run(one)
    assert (one["monthly_downloads"], one["dependents"]) == (300, 7)


def test_the_downloads_of_the_confirmed_package_only_raise_the_known_number(world):
    """The known number is of another package of the repository; the larger one says how much the
    tool is used."""
    address = NPM_DOWNLOADS
    known = {"package": ("a-core", "1.0.0"), "monthly_downloads": 5000}
    for count, expected in ((40, 5000), (90_000, 90_000)):
        world({}, "npm install a", _registry({"npm/a": "o/a"}) | {address: {"downloads": count}})
        one = _candidate(**known)
        assert _run(one)[0] == [{"manager": "npm", "name": "a", "confirmed_by": "readme"}]
        assert one["monthly_downloads"] == expected


def test_download_counts_may_come_in_a_list(monkeypatch):
    """Some statistics (cranlogs, for one) answer with a list. A wrong shape: use unread."""
    item = package_names.Stated("npm", "a", "manifest")
    in_list = REGISTRIES["npm"]._replace(downloads=("https://e.example/{}", (0, "downloads")))
    monkeypatch.setitem(REGISTRIES, "npm", in_list)
    answers = (('[{"downloads": 7}]', 7), ("[]", None), ('{"downloads": 7}', None))
    for answer, count in answers:
        row = factories.candidate("o/a")
        monkeypatch.setattr(package_names.remote_search, "read_https", lambda _, text=answer: text)
        package_names._renew(row, item, {})
        assert row.get("monthly_downloads") == count
        assert row.get("usage_unread", False) == (count is None)


def test_the_newest_stable_version_goes_by_its_date_not_by_its_text(monkeypatch):
    versions = [
        {"versionKey": {"version": "0.10.0"}, "publishedAt": "2026-05-01"},
        {"versionKey": {"version": "0.9.0"}, "publishedAt": "2026-01-01"},
        {"versionKey": {"version": "0.11.0a1"}, "publishedAt": "2026-06-01", "isDefault": True},
    ]
    monkeypatch.setattr(
        deps_dev, "_package", lambda _s, _n, version=None: {"got": version, "versions": versions}
    )
    monkeypatch.setattr(deps_dev, "_of_pypi", lambda _: {})
    assert deps_dev.latest("pypi", "a")["got"] == "0.10.0"


def test_older_versions_are_chosen_by_date_whatever_their_order(monkeypatch):
    days = {"0.3": "2024-03-01", "0.1": "2024-01-01", "0.4": "2024-04-01", "0.2": "2024-02-01"}
    versions = [{"versionKey": {"version": v}, "publishedAt": day} for v, day in days.items()]
    monkeypatch.setattr(
        deps_dev, "_package", lambda _s, _n, version=None: version or {"versions": versions}
    )
    assert list(deps_dev.earlier("pypi", "a")) == ["0.3", "0.2", "0.1"]


@pytest.mark.parametrize(
    ("state", "unread"), [(503, True), (404, None)], ids=["service down", "no such package"]
)
def test_downloads_that_could_not_be_read_are_no_sign_that_nobody_uses_it(
    monkeypatch, state, unread
):
    def read(_address):
        raise Unavailable("x", None, net.Http(state))

    monkeypatch.setattr(package_names.remote_search, "read_https", read)
    row = factories.candidate("o/tool")
    package_names._renew(row, ownership.Stated("pypi", "tool", "readme"), {})
    assert row.get("usage_unread") is unread


def _down(world, monkeypatch, pages, *hosts):
    """`world` in which the packages of some registries cannot be read (503)."""
    world(*pages)
    read = remote_search.read_https

    def broken(url):
        if any(f"/systems/{host}/" in url for host in hosts):
            raise Unavailable("503", None, Http(503))
        return read(url)

    monkeypatch.setattr(remote_search, "read_https", broken)


def test_what_was_found_stays_when_another_registry_cannot_be_read(world, monkeypatch):
    cargo = _registry({"cargo/a": "o/a"}, "SLSA_ATTESTATION")
    _down(world, monkeypatch, ({}, "", cargo), "npm")
    found, notes = _run(_candidate(language="Rust"))
    assert factories.without_facts(found) == [
        {"manager": "cargo", "name": "a", "confirmed_by": "attestation"}
    ]
    assert "503" in notes[Side("packages", "o/a")]
    manifests = {"package.json": '{"name": "a"}', "pyproject.toml": '[project]\nname = "a"'}
    _down(world, monkeypatch, (manifests, "", _registry({"npm/a": "o/a"})), "pypi")
    found, notes = _run(_candidate())
    assert [package["manager"] for package in found or []] == ["npm"] and "503" in notes[
        Side("packages", "o/a")
    ]


def test_known_vulnerabilities_of_a_go_module_are_read(world, monkeypatch):
    """The path proves the module, but its warnings stand only in the registry's record."""
    module = {"go.mod": "module github.com/o/a/v2\n"}
    name = "go/github.com/o/a/v2"
    pages = _registry({name: "o/a"}, advisories=["GO-1"])
    row = {"manager": "go", "name": "github.com/o/a/v2", "confirmed_by": "manifest"}
    world(module, "", pages)
    one = _candidate(language="Go")
    assert _run(one)[0] == [row] and one["advisories"] == ["GO-1"]
    _down(world, monkeypatch, (module, "", pages), "go")
    found, notes = _run(_candidate(language="Go"))
    assert found == [row] and "503" in notes[Side("packages", "o/a")]  # not checked is said


def test_the_signed_package_goes_before_an_unproven_one_with_the_likely_name(world):
    """hey-api/hey-api: npm `hey-api` is an empty trial, `@hey-api/openapi-ts` the product."""
    pages = _registry({"npm/a": "o/a"}) | _registry({"npm/@o/real": "o/a"}, "SLSA_ATTESTATION")
    world({}, "", pages)
    one = _candidate(language="TypeScript", package=("@o/real", "1.0.0"))
    assert [package["name"] for package in _run(one)[0] or []] == ["@o/real"]


def test_an_npm_name_is_proven_by_its_manifest_in_the_workspace(world, monkeypatch):
    world({}, "", _registry({"npm/a": "o/a"}))

    def read(path, *_, **__):
        if path == "repos/o/a/contents/packages/a/package.json":
            return '{"name": "a"}'
        return ""

    monkeypatch.setattr(remote_search, "read_github", read)
    found, _ = _run(_candidate(language="TypeScript"))
    assert factories.without_facts(found) == [
        {"manager": "npm", "name": "a", "confirmed_by": "manifest"}
    ]


def test_an_abandoned_package_without_proof_is_not_shown(world):
    world({}, "", _registry({"npm/a": "o/a"}))
    assert _run(_candidate(language="TypeScript", github_release="2028-01-01"))[0] is None


def test_a_package_that_moved_to_another_repository_of_the_owner_is_confirmed(world):
    """inversify: the npm record names inversify/monorepo now, older versions InversifyJS."""
    pages = _registry({"npm/a": "o/monorepo"})
    base = f"{DEPS}/npm/packages/a"
    old = {"versionKey": {"version": "0.9.0"}, "publishedAt": "2020-01-01T00:00:00Z"}
    pages[base]["versions"][0]["publishedAt"] = "2026-12-01T10:00:00Z"
    pages[base]["versions"].append(old)
    pages[f"{base}/versions/0.9.0"] = {
        "relatedProjects": [{"projectKey": {"id": "github.com/o/a"}, "relationProvenance": "X"}]
    }
    manifest = {"package.json": '{"name": "a"}'}
    world(manifest, "", pages)
    row = {"manager": "npm", "name": "a", "confirmed_by": "manifest"}
    assert _run(_candidate())[0] == [row]
    del pages[f"{base}/versions/0.9.0"]  # no older version names it: no proof
    world(manifest, "", pages)
    assert _run(_candidate())[0] is None


def test_an_unread_record_does_not_make_way_for_a_side_package(world, monkeypatch):
    pages = _registry({"npm/a": "o/a", "npm/a-eslint-plugin": "o/a"})
    manifest = {"package.json": '{"name": "a"}'}
    world(manifest, "npm install a\n\nnpm install a-eslint-plugin", pages)
    read = remote_search.read_https

    def broken(url):
        if "/packages/a/versions" in url:
            raise Unavailable("503", None, Http(503))
        return read(url)

    monkeypatch.setattr(remote_search, "read_https", broken)
    found, notes = _run(_candidate())
    assert not found and "503" in notes[Side("packages", "o/a")]


def test_a_crate_that_was_left_behind_brings_no_use(world):
    pages = _registry({"cargo/a": "o/a"})
    world({"Cargo.toml": '[package]\nname = "a"'}, "", pages)
    one = _candidate(github_release="2028-06-01", total_downloads=54321, ecosystem="cargo")
    one["package"] = ("a", "1.0.0")
    assert "outdated" in (_run(one)[0] or [])[0] and one["total_downloads"] is None


@pytest.mark.parametrize("folder", ["react", "@uppy/react"])
def test_the_folder_of_a_workspace_package_may_have_its_scope(monkeypatch, folder):
    """transloadit/uppy keeps `@uppy/react` in `packages/@uppy/react`."""

    def read(path, *_, **__):
        if path == f"repos/o/uppy/contents/packages/{folder}/package.json":
            return '{"name": "@uppy/react"}'
        raise Unavailable("404", None, Http(404))

    monkeypatch.setattr(remote_search, "read_github", read)
    package = {"manager": "npm", "name": "@uppy/react", "confirmed_by": None}
    assert package_claims._in_workspace("o/uppy", package)
    assert not package_claims._in_workspace("o/uppy", package | {"name": "@uppy/vue"})


def test_a_package_that_became_a_product_of_its_own_is_not_confirmed(world):
    """ultralytics was released from ultralytics/yolov5 once; it is ultralytics/ultralytics now."""
    pages = _registry({"npm/b": "o/b"})
    base = f"{DEPS}/npm/packages/b"
    old = {"versionKey": {"version": "0.9.0"}, "publishedAt": "2020-01-01T00:00:00Z"}
    pages[base]["versions"][0]["publishedAt"] = "2026-12-01T10:00:00Z"
    pages[base]["versions"].append(old)
    pages[f"{base}/versions/0.9.0"] = {
        "relatedProjects": [{"projectKey": {"id": "github.com/o/a"}, "relationProvenance": "X"}]
    }
    world({}, "npm install b", pages)
    assert _run(_candidate())[0] is None


@pytest.mark.parametrize(("signed", "expected"), [(True, ["dom"]), (False, [])])
def test_a_package_that_was_asked_for_needs_a_signed_origin_if_no_text_names_it(
    world, monkeypatch, signed, expected
):
    """react-dom: npm signs that it comes from react/react, whose README does not name it."""
    world({}, "", {})
    record = {"publishedAt": "2026-01-01T00:00:00Z"}
    monkeypatch.setattr(package_names.Reads, "record", lambda *_: record)
    monkeypatch.setattr(package_names.package_claims, "names_repository", lambda *_: signed)
    row = factories.candidate("o/react", asked_package="dom")
    package_names.add([row], {})
    found = [one for one in row.get("packages") or [] if one["confirmed_by"] == "attestation"]
    assert [one["name"] for one in found][:1] == expected
