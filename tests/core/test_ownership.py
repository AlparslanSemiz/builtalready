"""Which package belongs to a repository: manifests, install commands and signed origins."""

import pytest

from builtalready.core import ownership
from builtalready.core.ownership import Stated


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
    ],
)
def test_names_in_manifests(file, text, names):
    assert ownership.manifest_names(file, text) == names


@pytest.mark.parametrize(
    ("readme", "names"),
    [
        ("```sh\nnpm install --save-dev @o/a@1.2 react\n```", [("npm", "@o/a"), ("npm", "react")]),
        ("Run `npx create-app@latest my-app`", [("npm", "create-app"), ("npm", "my-app")]),
        ("pip install 'typer[all]>=0.9'", [("pypi", "typer")]),
        ("python -m pip install -U rich", [("pypi", "rich")]),
        ("uv tool install ruff@latest  # global", [("pypi", "ruff")]),
        ("uvx ruff check", [("pypi", "ruff"), ("pypi", "check")]),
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
    ],
)
def test_names_in_install_commands(readme, names):
    assert list(ownership.readme_names(readme)) == names


def test_manifest_names_come_first_and_count_once():
    stated = ownership.stated(
        {"pyproject.toml": '[project]\nname = "My_Tool"\n'}, "pip install my-tool\nnpm i my-tool"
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
        found = [{"manager": m, "name": n, "confirmed_by": "x"} for m, n in packages]
        return [package["name"] for package in ownership.in_order(found, "org/mytool")]

    assert order(("brew --cask", "other"), ("npm", "mytool")) == ["mytool", "other"]
    assert order(("brew", "MyTool"), ("npm", "mytool")) == ["MyTool", "mytool"]


def test_a_package_name_cannot_be_a_link():
    package = {"name": "x[y](https://evil.example)", "manager": "go", "confirmed_by": "manifest"}
    text = "\n".join(ownership.lines([{"name": "o/r", "packages": [package]}]))
    assert r"x\[y\]\(https://evil.example\) (go" in text
