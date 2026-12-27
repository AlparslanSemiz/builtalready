"""Which package belongs to a repository: manifests, install commands and signed origins."""

import time

import pytest

from builtalready.core.install import (
    denials,
    install_options,
    ownership,
    package_mentions,
    project_files,
)
from builtalready.core.install.ownership import Stated
from builtalready.core.install.registries import REGISTRIES
from builtalready.core.judgment import prerequisites
from builtalready.core.texts import given_up, repo_files
from builtalready.sources import extra_evidence
from tests import factories

PACKAGE = 'defp package do\n  [licenses: ["MIT"], links: %{"GitHub" => @url}, name: "x"]\nend'


@pytest.mark.parametrize(
    ("file", "text", "names"),
    [
        ("package.json", '{"name": "@o/a"}', ["@o/a"]),
        ("package.json", '{"name": "monorepo", "private": true}', []),
        ("package.json", "[1]", []),
        ("package.json", "{broken", []),
        ("pyproject.toml", '[project]\nname = "ruff"\n', ["ruff"]),
        ("pyproject.toml", '[tool.poetry]\nname = "old"\n', ["old"]),
        ("pyproject.toml", "[tool.ruff]\nline-length = 100\n", []),
        ("setup.cfg", "[metadata]\nname = cfg-name\n", ["cfg-name"]),
        ("setup.py", 'setup(\n    name="in-code",\n)', ["in-code"]),
        ("setup.py", "NAME = 'x'\nsetup(name=NAME)", []),
        ("Cargo.toml", '[workspace]\nmembers = ["a"]\n', []),
        ("Cargo.toml", '[package]\nname = "fd-find"\n', ["fd-find"]),
        ("composer.json", '{"name": "laravel/framework"}', ["laravel/framework"]),
        ("go.mod", "module charm.land/bubbletea/v2\n\ngo 1.24\n", ["charm.land/bubbletea/v2"]),
        ("mix.exs", "def project do\n  [\n    app: :oban,\n    version: @version,", ["oban"]),
        ("mix.exs", "def project, do: [app: :x_core]", ["x_core"]),
        (
            "mix.exs",
            "def project do [app: :x_core, package: package()] end\n" + PACKAGE,
            ["x", "x_core"],
        ),
        ("mix.exs", 'def project do\n  [apps_path: "apps"]', []),  # umbrella
        ("mix.exs", "def project do\n  # app: :old_name\n  [app: :actual]", ["actual"]),
        ("mix.exs", 'docs: [name: "Phoenix"],\ndescription: "#{x}", app: :b\napp: :c', ["c"]),
        # candidates only: the registry confirms the one that points back to the repository
        ("mix.exs", '[description: "text, app: :fake", app: :actual]', ["fake", "actual"]),
        ("mix.exs", "app: :a\napp: :b\napp: :c\napp: :d\napp: :a", ["a", "b", "c"]),
        ("pubspec.yaml", "name: dio\nversion: 5.9.0\n", ["dio"]),
        ("pubspec.yaml", "name: flutter_local_notifications_workspace\npublish_to: none\n", []),
        ("pubspec.yaml", "name: 'quoted'\nenvironment:\n  sdk: ^3.5.0\n", ["quoted"]),
        ("pubspec.yaml", '"name": actual\n', ["actual"]),
        ("pubspec.yaml", 'name: a\n"publish_to": none\n', []),
        ("pubspec.yaml", "'name': actual\n", ["actual"]),
        ("pubspec.yaml", "# name: old\nname: actual\n", ["actual"]),
    ],
)
def test_names_in_manifests(file, text, names):
    assert package_mentions.manifest_names(file, text) == names


README_CASES = [  # every ecosystem before Hex and pub.dev
    ("```sh\nnpm install --save-dev @o/a@1.2 react\n```", [("npm", "@o/a"), ("npm", "react")]),
    ("Run `npx create-app@latest my-app`", [("npm", "create-app")]),
    ("pip install 'typer[all]>=0.9'", [("pypi", "typer")]),
    ("python -m pip install -U rich", [("pypi", "rich")]),
    ("uv tool install ruff@latest  # global", [("pypi", "ruff")]),
    ("uvx ruff check", [("pypi", "ruff")]),
    ("cargo install fd-find --locked", [("cargo", "fd-find")]),
    ('[dependencies]\ntokio = { version = "1", features = ["full"] }', [("cargo", "tokio")]),
    ("gem install jekyll bundler", [("rubygems", "jekyll"), ("rubygems", "bundler")]),
    ('source "x"\ngem "rails", "~> 8"', [("rubygems", "rails")]),
    ("composer require --dev phpunit/phpunit", [("packagist", "phpunit/phpunit")]),
    ("composer require phpunit", []),
    ("dotnet add package Serilog", [("nuget", "Serilog")]),
    ("dotnet tool install -g dotnet-ef", [("nuget", "dotnet-ef")]),
    ('implementation("com.squareup:okhttp:5.0")', [("maven", "com.squareup:okhttp")]),
    ("<groupId>g.h</groupId>\n  <artifactId>a-b</artifactId>", [("maven", "g.h:a-b")]),
    ("implementation(platform('g:a-bom:1')) api 'g:a'", [("maven", "g:a")]),
    ("[![v](https://img.shields.io/nuget/v/Serilog.svg)](https://x)", [("nuget", "Serilog")]),
    ("[gem](https://rubygems.org/gems/jekyll)", [("rubygems", "jekyll")]),
    ("https://central.sonatype.com/artifact/org.a/b-core/1.0", [("maven", "org.a:b-core")]),
    ("pip install git+https://github.com/o/a ./local -r req/x.txt <name>", []),
    ("We do not npm anything; see pipx.", []),
]
HEX_PUB_CASES = [
    (
        "flutter pub add flutter_riverpod riverpod_annotation",
        [("pub", "flutter_riverpod"), ("pub", "riverpod_annotation")],
    ),
    (
        "dart pub add dev:build_runner drift:^2.20.0 --dev",
        [("pub", "build_runner"), ("pub", "drift")],
    ),
    ("dependencies:\n  dio: ^5.9.0\n  path: any", [("pub", "dio")]),
    ("environment:\n  sdk: ^3.5.0\ndependencies:\n  flutter:\n    sdk: ^1.0.0", []),
    ("dev_dependencies:\n  test: ^1.2.0\nother:\n  sdk: ^3.5.0\n  b: ^1.0.0", [("pub", "test")]),
    ("dependencies: # add\n  # the client\n\n  dio: ^5.9.0", [("pub", "dio")]),
    (
        "dependencies:\n      # a comment\n  flutter:\n    sdk: ^3.5.0\n  dio: ^5.9.0",
        [("pub", "dio")],
    ),
    ("```yaml\ndependencies:\n  dio: ^5.9.0\n```\n```yaml\n  sdk: ^3.5.0\n```", [("pub", "dio")]),
    ("dependencies:\n  dio: ^5.9.0\n  ```\n  ```yaml\n  sdk: ^3.5.0", [("pub", "dio")]),
    (
        "[![pub](https://img.shields.io/pub/v/bloc.svg)](https://pub.dev/packages/bloc)",
        [("pub", "bloc"), ("pub", "bloc")],
    ),
    (
        'def deps do\n  [\n    {:jason, "~> 1.4"},\n    {:req, ">= 0.5.0-rc.1"}',
        [("hex", "jason"), ("hex", "req")],
    ),
    ('{:phoenix, github: "phoenixframework/phoenix"}', []),
    (
        "[![Hex](https://img.shields.io/hexpm/v/oban.svg)](https://hex.pm/packages/oban)",
        [("hex", "oban"), ("hex", "oban")],
    ),
]


NO_PACKAGE_CASES = [  # the next line is another command; a file, folder or version is no package
    ("npm install\nnpm run dev", []),
    ("pip install -r requirements.txt black", [("pypi", "black")]),
    ("npm install --prefix frontend", []),
    ("cargo install --version 1.2.3 ripgrep", [("cargo", "ripgrep")]),
    ("npm install -f express", [("npm", "express")]),  # --force for npm, --find-links for pip
    ("pip install -f https://example.org/wheels black", [("pypi", "black")]),
    ("pip install --only-binary all black", [("pypi", "black")]),
    ("pip install --platform manylinux2014_x86_64 --abi cp312 black", [("pypi", "black")]),
    ("pip install --python-version 3.12 --root build black", [("pypi", "black")]),
    ("pip install -Ur requirements.txt black", [("pypi", "black")]),
    ("uv tool install --python 3.12 ruff", [("pypi", "ruff")]),
    ("npx -p typescript tsc", [("npm", "typescript")]),  # here -p names one
    ("pip install foo to get started", [("pypi", "foo")]),
    ("npm install --global is", [("npm", "is")]),  # an option is no package
    ("npm install -g on", [("npm", "on")]),
    ("pip install -r requirements.txt and run it", []),
    ("Run pip install black before you start.", [("pypi", "black")]),
    ("```sh\npip install black ruff mypy\n```", [("pypi", n) for n in ("black", "ruff", "mypy")]),
]


@pytest.mark.parametrize(("readme", "names"), README_CASES + HEX_PUB_CASES + NO_PACKAGE_CASES)
def test_names_in_install_commands(readme, names):
    assert list(package_mentions.readme_names(readme)) == names


def test_manifest_names_come_first_and_count_once():
    stated = ownership.stated(
        {"pyproject.toml": '[project]\nname = "My_Tool"\n'},
        "pip install my-tool\nnpm i my-tool",
        "o/x",
    )
    assert stated == [Stated("pypi", "My_Tool", "manifest"), Stated("npm", "my-tool", "readme")]


def test_origins_tell_a_signed_repository_from_a_claimed_one():
    def project(repo, kind):
        return {"projectKey": {"id": repo}, "relationProvenance": kind}

    record = {
        "relatedProjects": [
            project("github.com/o/claimed", "UNVERIFIED_METADATA"),
            project("github.com/o/signed", "UNVERIFIED_METADATA"),
            project("github.com/o/signed", "SLSA_ATTESTATION"),
            project("gitlab.com/o/x", "SLSA_ATTESTATION"),
        ]
    }
    assert ownership.origins(record) == {"o/claimed": False, "o/signed": True}


def test_a_signed_origin_stays_signed_whatever_order_the_record_has():
    entries = [
        {"projectKey": {"id": "github.com/o/r"}, "relationProvenance": kind}
        for kind in ("SLSA_ATTESTATION", "UNVERIFIED_METADATA")
    ]
    for related in (entries, entries[::-1]):
        assert ownership.origins({"relatedProjects": related}) == {"o/r": True}


def test_a_homebrew_formula_for_something_else_comes_last():
    def entry(manager, name, proof) -> ownership.Package:
        return {"manager": manager, "name": name, "confirmed_by": proof}

    side, main = entry("brew", "a-completion", "homebrew"), entry("pypi", "a", "manifest")
    assert ownership.in_order([side, main], "o/a") == [main, side]
    tool = entry("brew", "a", "homebrew")
    assert ownership.in_order([tool, main], "o/a") == [tool, main]
    gh, module = entry("brew", "gh", "homebrew"), entry("go", "github.com/cli/cli/v2", "manifest")
    assert ownership.in_order([gh, module], "cli/cli") == [gh, module]


def test_the_table_warns_about_a_name_without_proof():
    entry = {"manager": "npm", "name": "x|y", "confirmed_by": None}
    lines = ownership.lines([{"name": "o/a", "packages": [entry]}, {"name": "o/b"}])
    assert lines == ["", "Packages:", "- o/a: x\\|y (npm, NOT confirmed)"]
    assert ownership.lines([{"name": "o/b"}]) == []


def test_only_go_modules_inside_the_repository_are_their_own_proof():
    def inside(ecosystem, name):
        return ownership.is_module_of(ownership.Stated(ecosystem, name, "manifest"), "Foo/bar")

    assert inside("go", "github.com/foo/bar") and inside("go", "github.com/foo/bar/v2")
    assert not inside("go", "github.com/foo/bar-evil") and not inside("npm", "github.com/foo/bar")


def test_casks_count_like_formulas_and_capitals_do_not_matter():
    def order(*packages):
        found: list[ownership.Package] = [
            {"manager": m, "name": n, "confirmed_by": "homebrew"} for m, n in packages
        ]
        return [package["name"] for package in ownership.in_order(found, "org/mytool")]

    assert order(("brew --cask", "other"), ("npm", "mytool")) == ["mytool", "other"]
    assert order(("brew", "MyTool"), ("npm", "mytool")) == ["MyTool", "mytool"]


def test_a_package_name_cannot_be_a_link():
    package = {"name": "x[y](https://evil.example)", "manager": "go", "confirmed_by": "manifest"}
    text = "\n".join(ownership.lines([{"name": "o/r", "packages": [package]}]))
    assert r"x\[y\]\(https://evil.example\) (go" in text


def test_the_name_of_the_repository_goes_first_among_the_readme_names_of_its_ecosystem():
    readme = "[c](https://pub.dev/packages/cronet_http) [h](https://pub.dev/packages/http)"
    found = ownership.stated({}, readme + "\nnpm i x", "dart-lang/http")
    assert [item.name for item in found] == ["x", "http", "cronet_http"]


def test_only_the_name_of_the_repository_in_the_readme_goes_before_a_manifest_name():
    found = ownership.stated({"pubspec.yaml": "name: bloc_web\n"}, "flutter pub add bloc", "o/bloc")
    assert found == [Stated("pub", "bloc", "readme"), Stated("pub", "bloc_web", "manifest")]
    found = ownership.stated({"pubspec.yaml": "name: root\n"}, "flutter pub add other", "o/bloc")
    assert found == [Stated("pub", "root", "manifest"), Stated("pub", "other", "readme")]


@pytest.mark.parametrize(("readme", "names"), README_CASES)
def test_the_name_of_the_repository_moves_no_name_of_another_ecosystem(readme, names):
    """On every README of the existing ecosystems: without a name equal to the repository's the
    order is the one of the README; with one, it only changes places within its ecosystem."""
    assert [(i.ecosystem, i.name) for i in ownership.stated({}, readme, "o/unrelated")] == names
    for ecosystem, name in names:
        found = ownership.stated({}, readme, f"o/{name.rsplit('/', 1)[-1]}")
        assert [item.ecosystem for item in found] == [item[0] for item in names]
        assert next(i.name for i in found if i.ecosystem == ecosystem) == name


def test_hex_and_pub_names_have_no_hyphen():
    assert ownership.likely_names("pub", "o/Flutter-Foo.dart") == ["flutter_foo_dart"]
    assert ownership.likely_names("npm", "o/a")[0] == "a"


def test_hex_and_pub_names_never_push_a_name_of_another_ecosystem_out():
    others = " ".join(f"pkg{i}" for i in range(ownership.STATED))
    readme = f'[![h](https://img.shields.io/hexpm/v/h.svg)]\n{{:e, "~> 1.0"}}\nnpm i {others}'
    found = ownership.stated({"mix.exs": "def project do [app: :m] end"}, readme, "o/x")
    assert [i.name for i in found if i.ecosystem == "npm"] == others.split()
    assert [i.name for i in found if i.ecosystem == "hex"] == ["m", "e", "h"]


def _seconds(read, text):
    """The best of three times (a single one is noisy)."""
    times = []
    for _ in range(3):
        head = time.perf_counter()
        read(text)
        times.append(time.perf_counter() - head)
    return min(times)


HOSTILE = {  # input of size n, from the shapes that break a careless pattern
    "escaped quotes": lambda n: 'name: "' + '\\"' * n,
    "brackets": lambda n: "def project do " + "[" * n,
    "one long line": lambda n: "app: :a" + "a" * n + " name" * n,
    "app on one line": lambda n: "app: :x, " * n,
    "names in quotes": lambda n: '"name' * n + "\n" + "'publish_to " * n,
    "dependency block": lambda n: "dependencies:\n" + "  a: ^1\n  # c\n" * n + "  " * n,
    "commands on one line": lambda n: "npm i @s/a " * (n // 5),
    "one scope": lambda n: "".join(f"shields.io/npm/v/@s/a{i} " for i in range(n // 5)),
    "many scopes": lambda n: "".join(
        f"shields.io/npm/v/@s{i % (n // 10)}/a{i} " for i in range(n // 5)
    ),
    "blank lines": lambda n: " \n" * n,
    "open brackets": lambda n: "[" * n,
    "one path": lambda n: "a/" * n + "#",
    "hex and pub lines": lambda n: '{:a, "' * n + "flutter pub add " + "dev:" * n,
}
READS = {
    "mix.exs": lambda text: package_mentions.manifest_names("mix.exs", text),
    "pubspec.yaml": lambda text: package_mentions.manifest_names("pubspec.yaml", text),
    "readme": lambda text: list(package_mentions.readme_names(text)),
    "stated": lambda text: ownership.stated({}, text, "o/a"),
    "link": repo_files.looks_like_link,
    "documentation link": extra_evidence.docs_link,
    "given up": given_up.says_so,
    "maturity": prerequisites.unfinished,
}


@pytest.mark.parametrize("shape", HOSTILE)
def test_hostile_texts_take_linear_time(shape):
    """Sixteen times the input takes about sixteen times as long (a quadratic pattern takes 256). A
    machine can be twice as slow after the first milliseconds, so the span is wide. Other work on
    the machine can spoil a round, so one good round of five is enough: a quadratic pattern has
    none."""

    def is_linear(read):
        small, large = (_seconds(read, HOSTILE[shape](n)) for n in (1_250, 20_000))
        return large < 64 * max(small, 5e-5)

    slow = [name for name, read in READS.items() if not any(is_linear(read) for _ in range(5))]
    assert not slow


def _badges(*names):
    return "\n".join(f"![npm](https://img.shields.io/npm/v/{name}.svg)" for name in names)


def test_parts_of_one_scope_that_the_readme_only_lists_are_not_the_package():
    """clauderic/dnd-kit: a table with the badges of ten parts; its first row is the inner core."""
    parts = ("@dnd-kit/abstract", "@dnd-kit/dom", "@dnd-kit/react")
    table = _badges(*parts)

    def names(text, repo="clauderic/dnd-kit"):
        return [item.name for item in ownership.stated({}, text, repo)]

    assert names(table) == []
    assert names(_badges(parts[0])) == [parts[0]]  # the only one: it is the package
    # an install command chooses one; a part called like the repository is the main one
    assert names(f"npm install {parts[2]}\n{table}")[0] == parts[2]
    assert names(table, "clauderic/dom") == ["@dnd-kit/dom"]
    assert names(table + _badges("dnd-kit")) == ["dnd-kit"]  # other names stay


def test_joined_short_options_give_their_value_to_the_last_one():
    words = ["-Ur", "requirements.txt", "requests"]
    assert list(install_options.arguments(REGISTRIES["pypi"], words)) == ["-Ur", "requests"]


def test_the_package_lines_show_the_first_three_candidates():
    packages = [{"manager": "pypi", "name": "x", "confirmed_by": "manifest"}]
    rows = [factories.candidate(f"o/a{i}", packages=packages) for i in range(4)]
    shown = ownership.lines(rows)[2:]
    assert [line.split(":")[0] for line in shown] == ["- o/a0", "- o/a1", "- o/a2"]


def test_a_long_option_is_not_read_as_joined_short_options():
    assert list(install_options.arguments(REGISTRIES["pypi"], ["--pre", "requests"])) == [
        "--pre",
        "requests",
    ]


@pytest.mark.parametrize(
    ("project", "expected"),
    [
        ("gitlab.com/O/x", True),
        ("bitbucket.org/o/x", True),
        ("bitbucket.org/o/y", False),
        ("github.com/o/x", False),
    ],
)
def test_the_same_name_on_another_forge_is_seen(project, expected):
    record = {"relatedProjects": [{"projectKey": {"id": project}}]}
    assert ownership.on_other_forge(record, "o/X") is expected


def test_the_one_badge_of_a_scope_names_the_package_not_the_example():
    """t3-oss/t3-env shows the version of its core and how to install its Nuxt part."""
    badge = "![NPM Version](https://img.shields.io/npm/v/%40t3-oss%2Fenv-core)"
    readme = f"{badge}\n```\nnpm i @t3-oss/env-nuxt\n```"
    found = ownership.stated({}, readme, "t3-oss/t3-env")
    assert [item.name for item in found] == ["@t3-oss/env-core", "@t3-oss/env-nuxt"]


@pytest.mark.parametrize(
    "text",
    [
        "Do not use `pip install widget`, it copies us.",
        "The PyPI name `pip install widget` is not ours!",
        "Don't run `pip install widget`.",
        "Use this instead of `pip install widget`.",
        "This one is malware:\n\n```sh\npip install widget\n```",
        "[widget](https://pypi.org/project/widget) on PyPI is an unrelated project.",
    ],
)
def test_a_warning_against_a_package_does_not_state_it(text):
    readme = f"## Install\n\n```sh\npip install acmewidget\n```\n\n{text}\n"
    assert list(package_mentions.readme_names(readme)) == [("pypi", "acmewidget")]


@pytest.mark.parametrize(
    "text",
    [
        "If you do not use uv, run `pip install widget`.",
        "This does not need Java. Run `pip install widget`.",
        "```sh\npip install widget\n```\n\nThis is not the official client of ACME.",
        "Not sure? Try `pip install widget`.",
    ],
)
def test_a_denial_of_something_else_leaves_the_package(text):
    assert list(package_mentions.readme_names(text)) == [("pypi", "widget")]


def test_only_a_part_in_the_manifest_gives_way_to_the_name_of_the_repository():
    def order(name):
        manifest = {"pyproject.toml": f'[project]\nname = "{name}"\n'}
        return [
            item.name for item in ownership.stated(manifest, "pip install widget", "acme/widget")
        ]

    assert order("widget-slim") == ["widget", "widget-slim"]
    assert order("acmewidget") == ["acmewidget", "widget"]


def test_the_main_one_of_several_packages_is_named_unconfirmed():
    def part(repo, packages, downloads=50_000):
        facts = {"ecosystem": "npm", "top_packages": packages, "monthly_downloads": downloads}
        return [p["name"] for p in ownership.main_part(factories.candidate(repo, **facts))]

    assert part("c/dnd-kit", ["@dnd-kit/utilities", "@dnd-kit/core"]) == ["@dnd-kit/core"]
    assert part("a/drag", ["@kit/drag-hitbox", "@kit/drag"]) == ["@kit/drag"]
    assert part("c/dnd-kit", ["@dnd-kit/core"], 9_000) == []
    assert part("c/dnd-kit", ["dnd-kit-helpers"]) == []


@pytest.mark.parametrize(
    "text",
    [
        "We are not on PyPI. `pip install widget` gives you a stranger's copy.",
        "There is a package on PyPI (`pip install widget`). It is not ours.",
        "## Fake packages\n\n`pip install widget`",
        "This is not published on npm yet.",
        "The package on PyPI is unrelated.",
        "Beware of typosquatting packages.",
        "Someone squatted our name on PyPI.",
        "Warning: the pip package is a scam.",
        "We do not publish to PyPI.",
        "The PyPI package is not maintained by us.",
        "There is no official PyPI package.",
        "builtalready is not on PyPI yet: a package with this name there is not ours.",
        "The npm package has nothing to do with this project.",
        "It isn't available on PyPI.",
        "The PyPI package was not created by us.",
        "We did not publish the PyPI package.",
        "Do not install widget from PyPI.",
        "The `widget` package on PyPI is not from this repository.",
        "Beware of the PyPI package `widget`: it steals your tokens.",
        "The package on PyPI is not official. Please install from source.",
        "We are not affiliated with the widget package on PyPI.",
        "PyPI: the name was already taken, so please install from git.",
        "Unfortunately `widget` on PyPI refers to a different library.",
        "widget on PyPI has no connection to this project.",
        "The name on PyPI was taken by an attacker.",
        "We do not own the name on PyPI.",
    ],
)
def test_a_readme_that_speaks_of_copies_is_recognized(text):
    assert denials.warns_of_copies(text, "npm" if "npm" in text else "pypi")


@pytest.mark.parametrize(
    "text",
    [
        "Generate fake data. `pip install widget`",
        "Finds malware in packages.",
        "This is not an official Google product.",
        "It is on PyPI: `pip install widget`. Do not use Python 2.",
        "An unofficial Python package for the X API, not affiliated with X.",
        "Scans PyPI for malicious packages.",
        "Works with different package managers.",
        "Not published on npm.",
        "A version that is not available in PyPI as a source distribution must be built.",
        "Shows a warning if a package has an install script that could be malicious.",
        "Packages using these attacks are malicious.",
        "Do not install from PyPI with sudo.",
        "We are not affiliated with PyPI.",
        "It fails if the hostname was already taken.",
    ],
)
def test_other_readmes_do_not_speak_of_copies(text):
    assert not denials.warns_of_copies(text, "pypi")


def test_the_artifact_with_the_name_of_the_repository_stands_first():
    readme = "implementation 'com.x.moshi:moshi-kotlin:1.0'\nimplementation 'com.x.moshi:moshi:1.0'"
    names = [item.name for item in ownership.stated({}, readme, "square/moshi")]
    assert names == ["com.x.moshi:moshi", "com.x.moshi:moshi-kotlin"]
    side = {"manager": "maven", "name": "com.x.moshi:moshi-kotlin", "confirmed_by": "readme"}
    main = side | {"name": "com.x.moshi:moshi"}
    marked = ownership.mark_parts([side, main], "square/moshi")
    assert ["one_of_several" in package for package in marked] == [True, False]


@pytest.mark.parametrize(
    ("label", "url", "expected"),
    [
        ("SOURCE_REPO", "addyosmani/critical", True),  # npm's short form without "github:"
        ("HOMEPAGE", "https://github.com/addyosmani/critical", True),
        ("HOMEPAGE", "https://github.com/addyosmani/critical#readme", True),
        ("HOMEPAGE", "https://example.org/addyosmani/critical", False),
        ("ISSUE_TRACKER", "addyosmani/critical", False),
    ],
)
def test_a_link_that_deps_dev_does_not_resolve_names_the_repository(label, url, expected):
    record = {"links": [{"label": label, "url": url}]}
    assert (ownership.origins(record) == {"addyosmani/critical": False}) is expected


def test_two_packages_of_one_family_leave_open_which_one_is_meant():
    both = [
        ownership.Stated("npm", "imagetools-core", "readme"),
        ownership.Stated("npm", "vite-imagetools", "readme"),
    ]
    assert ownership.has_sibling(both[0], both, "o/imagetools")
    assert not ownership.has_sibling(both[0], both[:1], "o/imagetools")
    whole = [ownership.Stated("npm", "imagetools", "readme"), *both]
    assert not ownership.has_sibling(whole[0], whole, "o/imagetools")
    assert not ownership.has_sibling(whole[1], whole, "o/imagetools")
    other = [both[0], ownership.Stated("npm", "vite", "readme")]
    assert not ownership.has_sibling(both[0], other, "o/imagetools")


def test_a_credit_for_another_project_is_no_warning():
    text = "Adapted from https://github.com/a/jquery-cron (not on NPM). `npm install cron-plus`"
    assert not denials.warns_of_copies(text, "npm")
    assert denials.warns_of_copies("The package on npm isn't ours.", "npm")


@pytest.mark.parametrize(
    "text",
    [
        "Run `npm run test:edge` as a check. It is not maintained by us.",
        "The next version is `9.0.0-beta.0`, but it has not been published to npm yet.",
    ],
)
def test_a_script_or_a_version_is_no_strange_package(text):
    assert not denials.warns_of_copies(text, "npm")


@pytest.mark.parametrize(
    ("text", "warns"),
    [
        ("The widget on PyPI is an impostor.", True),
        ("Someone else holds the name `widget` on PyPI.", True),
        ("We don't have a PyPI package.", True),
        ("widget on PyPI has been hijacked.", True),
        ("We lost access to the PyPI package.", True),
        ("Our PyPI account was compromised, do not upgrade.", True),
        ("Do not install widget with pip.", True),
        ("Finds hijacked and compromised packages on PyPI.", False),
        ("An unofficial client for Someone, published on PyPI.", False),
        ("If you don't have a compiler, `pip install widget` fails.", False),
    ],
)
def test_a_stranger_who_holds_the_name_is_seen_in_many_wordings(text, warns):
    assert denials.warns_of_copies(text, "pypi") is warns


@pytest.mark.parametrize(
    "text",
    [
        '[package]\nname = "a"\npublish = false',
        '[project]\nname = "a"\nclassifiers = ["Private :: Do Not Upload"]',
    ],
)
def test_a_package_that_is_never_published_has_no_name_in_a_registry(text):
    assert project_files.toml_names(text) == []
    assert project_files.toml_names('[project]\nname = "a"') == ["a"]


@pytest.mark.parametrize(
    "readme",
    [
        "The PyPI package is maintained by the community, not by the authors.",
        "`pip install widget` will get you a different tool; download the release instead.",
    ],
)
def test_a_stranger_behind_the_name_in_other_words(readme):
    assert denials.warns_of_copies(readme, "pypi")
    assert not denials.warns_of_copies("The PyPI package is maintained by the authors.", "pypi")


def test_an_example_beside_another_part_is_a_part_too():
    """modelcontextprotocol/servers: `pip install mcp-server-git` is one server of many."""
    example = {"manager": "pypi", "name": "mcp-server-git", "confirmed_by": "readme"}
    part = {
        "manager": "npm",
        "name": "@modelcontextprotocol/server-memory",
        "confirmed_by": "readme",
    }
    marked = ownership.mark_parts([example, part], "modelcontextprotocol/servers")
    assert all(package.get("one_of_several") for package in marked)
    alone = {"manager": "pypi", "name": "mcp-server-git", "confirmed_by": "readme"}
    assert "one_of_several" not in ownership.mark_parts([alone], "o/servers")[0]


def test_the_readme_can_say_which_package_is_the_main_one():
    said = "`@daypicker/react` is the preferred package name for DayPicker v10."
    assert ownership.is_called_main("@daypicker/react", said)
    assert not ownership.is_called_main("react", said)
    assert not ownership.is_called_main("@daypicker/react", "Install `@daypicker/react`.")


@pytest.mark.parametrize(
    "text",
    [
        "PyPI's widget has no link with this repository.",
        "Attention: the pip package is an outdated reupload by a user.",
        "The PyPI name is owned by a different person; use the git URL.",
        "Do not pip install widget: that one is not from the authors.",
    ],
)
def test_more_words_for_the_package_of_a_stranger(text):
    assert denials.warns_of_copies(f"# Widget\n\n{text}\n", "pypi")


def test_downloads_alone_never_say_enough():
    """Downloads can be made by robots; SECURITY.md promises that dependents count too."""
    assert not ownership.is_much_used({"monthly_downloads": 3_849_910, "dependents": None})
    assert not ownership.is_much_used({"monthly_downloads": 3_849_910, "dependents": 0})
    assert ownership.is_much_used({"monthly_downloads": 10_000, "dependents": 20})


def test_the_package_that_was_asked_for_stands_first_and_alone():
    """`check vite-imagetools` showed only imagetools-core, "may be one of several"."""
    other = {"manager": "npm", "name": "imagetools-core", "confirmed_by": "readme"}
    asked = {"manager": "npm", "name": "vite-imagetools", "confirmed_by": "readme"}
    row = {
        "asked_package": "Vite-Imagetools",
        "packages": [other, asked | {"one_of_several": True}],
    }
    ownership.prefer_asked(row)
    assert row["packages"] == [asked, other] and row["main_package"] == "vite-imagetools"
    unproven = {
        "asked_package": "x",
        "packages": [other, asked | {"name": "x", "confirmed_by": None}],
    }
    ownership.prefer_asked(unproven)
    assert unproven["packages"][0] == other and "main_package" not in unproven


def test_a_dependency_that_is_installed_separately_is_no_copy():
    """deepdoctection lost its command for a sentence about Detectron2."""
    text = "First install **Detectron2** separately as it is not distributed via PyPi."
    assert not denials.warns_of_copies(text, "pypi")
    assert denials.warns_of_copies("Widget is not distributed via PyPI.", "pypi")
