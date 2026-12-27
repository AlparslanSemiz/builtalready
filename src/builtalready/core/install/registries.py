"""What is known about each package registry (pure data): one record per registry, and nothing about
a single registry elsewhere, except how its own service is read (`sources.registries.
registry_records`, only for those that deps.dev does not know).

- `package_mentions` finds the names that a manifest or a README states.
- `install_options` drops the options of an install command and their values.
- `ownership` compares and guesses names.
- `sources.registries` asks for downloads and dependents.

Every pattern runs in linear time on hostile text: anchored or bounded, no nested repeats."""

import re
from collections.abc import Callable
from typing import Any, NamedTuple

from builtalready.core.install import hex_pub, project_files
from builtalready.core.output_types import Manager

NAME = re.compile(r"(@[\w.-]+/)?[A-Za-z0-9][\w.-]*")
VENDOR_NAME = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
PUB_ARGUMENT = re.compile(r"(?:dev:|override:)?(\w+)(?::\S*)?")  # dev:name, name:^1.2


def _options(names: str) -> frozenset[str]:
    return frozenset(names.split())


def _argument(word: str, valid: re.Pattern[str] = NAME) -> str | None:
    """The package name in one word after an install command, without its version."""
    name = re.split(r"[\[=>~!]|(?<=.)@", word.strip("\"'(),:"), maxsplit=1)[0]
    return name if valid.fullmatch(name) else None


def _pub_argument(word: str) -> str | None:
    found = PUB_ARGUMENT.fullmatch(word.strip("\"'(),"))
    return found[1] if found else None


def _same_name(_owner: str, name: str) -> list[str]:
    return [name]


def _likely_npm(owner: str, name: str) -> list[str]:
    names = (name, name.removesuffix(".js"), f"@{owner}/{name}", owner, owner.removesuffix("js"))
    return list(dict.fromkeys(names))


def _likely_with_underscores(_owner: str, name: str) -> list[str]:
    return [re.sub(r"[-.]", "_", name)]


class Registry(NamedTuple):
    """One package registry. Only `name` is needed; leave out what does not exist there."""

    name: Manager  # as ecosyste.ms and deps.dev call it: it goes into their addresses unchanged

    # what a README says
    # install commands (patterns); a space and the packages follow. Anything else, such as
    # `install("x")`, goes into `declared`
    commands: tuple[str, ...] = ()
    valued: frozenset[str] = frozenset()  # options of these commands that take a value
    from_file: frozenset[str] = frozenset()  # those whose value lists packages (a file)
    argument: Callable[[str], str | None] = _argument  # the name in one word after a command;
    # None for an option, path, address or placeholder
    declared: tuple[re.Pattern[str], ...] = ()  # a dependency line of a project file
    block: Callable[[str], list[str]] | None = None  # the same where one line says too little
    page: re.Pattern[str] | None = None  # a link to the page of a package, or its version badge

    # project files in the root of a repository, in the order in which their names count
    manifests: tuple[tuple[str, Callable[[str], list[Any]]], ...] = ()

    # names
    normal: Callable[[str], str] = str.lower  # as the registry compares them
    likely: Callable[[str, str], list[str]] = _same_name  # for `owner/name` that states none
    # the part of a name to compare with the repository's (`group:artifact`, `vendor/name`)
    own_part: Callable[[str], str] = str
    # names of a later registry never take a place from the others (`ownership.stated`)
    own_share: bool = False

    # numbers
    languages: tuple[str, ...] = ()  # main languages of the repositories that publish there
    # its own statistics: address of the downloads of the last month, and the path (keys and
    # positions) to the number. Only if ecosyste.ms does not have them
    downloads: tuple[str, tuple[str | int, ...]] | None = None
    downloads_months: int = 1  # the number covers so many months


PYTHON = r"(?:python3?\s+-m\s+)?pip3?|pipx|uv(?:\s+(?:pip|tool))?|poetry|pdm"

# The order counts: names from the manifests and links of an earlier registry come first.
_ALL = (
    Registry(
        "npm",
        commands=(
            r"(?:npm|pnpm|yarn|bun)\s+(?:global\s+)?(?:install|i|add|dlx|exec)",
            r"(?:npx|pnpx|bunx)",
        ),
        valued=_options(
            "--prefix --registry --tag --omit --include --cpu --os --libc --install-strategy"
            " --before --cache --filter -F --dir -C --cwd"
        ),
        page=re.compile(r"(?:npmjs\.com/package|shields\.io/npm/v)/((?:@[\w.-]+/)?[\w.-]+)"),
        manifests=(("package.json", project_files.npm_names),),
        likely=_likely_npm,
        languages=("JavaScript", "TypeScript", "Vue", "Svelte", "Astro", "CoffeeScript"),
        downloads=("https://api.npmjs.org/downloads/point/last-month/{}", ("downloads",)),
    ),
    Registry(
        "pypi",
        commands=(rf"(?:{PYTHON})\s+(?:install|add|run)", r"uvx"),
        valued=_options(
            "-r --requirement --requirements -c --constraint --constraints --build-constraint"
            " -e --editable -i --index-url --extra-index-url --index --default-index"
            " --index-strategy -f --find-links -t --target --prefix --root --src --only-binary"
            " --no-binary --platform --python-platform --python-version --implementation --abi"
            " --progress-bar --proxy --cert --client-cert --trusted-host --timeout --retries --log"
            " --report --cache-dir --upgrade-strategy --exists-action --root-user-action"
            " --keyring-provider --use-feature --use-deprecated -C --config-setting"
            " --config-settings --global-option --install-option -p --python -m --group -G --extra"
            " --extras -E --optional --rev --tag --branch --marker --script --package --project"
            " --directory --env-file --config-file --resolution --prerelease --link-mode"
            " --exclude-newer --suffix --pip-args --source"
        ),
        from_file=frozenset({"-r", "--requirement", "--requirements", "-e", "--editable"}),
        page=re.compile(r"(?:pypi\.org/(?:project|p)|shields\.io/pypi/v)/([\w.-]+)"),
        manifests=(
            ("pyproject.toml", project_files.toml_names),
            ("setup.cfg", project_files.cfg_names),
            ("setup.py", project_files.SETUP_PY_NAME.findall),
        ),
        normal=lambda name: re.sub(r"[-_.]+", "-", name).lower(),
        languages=("Python",),
        downloads=(
            "https://pypistats.org/api/packages/{}/recent?period=month",
            ("data", "last_month"),
        ),
    ),
    Registry(
        "cargo",
        commands=(r"cargo\s+(?:install|binstall|add)",),
        valued=_options(
            "--version --vers --git --branch --tag --rev --path --features -F --registry --index"
            " --root --target --target-dir --bin --example --profile --config --color -j --jobs"
            " --manifest-path --package -p --rename"
        ),
        declared=(re.compile(r"(?m)^([\w-]+)\s*=\s*(?:\"\d|\{[^}\n]*\bversion\s*=)"),),
        page=re.compile(r"(?:crates\.io/crates|shields\.io/crates/v)/([\w-]+)"),
        downloads=("https://crates.io/api/v1/crates/{}", ("crate", "recent_downloads")),
        downloads_months=3,
        manifests=(("Cargo.toml", project_files.toml_names),),
        languages=("Rust",),
    ),
    # `go install` takes an address, and the page of a module has the address of its repository
    Registry("go", manifests=(("go.mod", project_files.GO_MODULE.findall),), languages=("Go",)),
    Registry(  # the name of a *.gemspec file is not known before it is read
        "rubygems",
        commands=(r"(?:gem\s+install|bundle\s+add)",),
        valued=_options(
            "--version -v --install-dir -i --bindir -n --source -s --trust-policy -P --platform"
            " --group -g --git --github --branch --ref --path --glob"
        ),
        declared=(re.compile(r"(?m)^[ \t]*gem[ \t]+[\"']([\w.-]+)[\"']"),),
        page=re.compile(r"(?:rubygems\.org/gems|shields\.io/gem/v|fury\.io/rb)/([\w.-]+)"),
        languages=("Ruby",),
    ),
    Registry(  # nor that of a *.csproj file
        "nuget",
        commands=(r"(?:dotnet\s+(?:add\s+(?:\S+\s+)?package|tool\s+install)|Install-Package)",),
        valued=_options(
            "--version -v --verbosity --framework -f --source -s --add-source --configfile"
            " --package-directory --tool-path -Version -Source -ProjectName"
        ),
        page=re.compile(
            r"(?:nuget\.org/packages|shields\.io/nuget/v(?:pre)?)/([\w.-]+)", re.IGNORECASE
        ),
        languages=("C#", "F#"),
    ),
    Registry(
        "packagist",
        commands=(r"composer\s+(?:global\s+)?(?:require|create-project)",),
        valued=_options("--working-dir -d --repository --stability -s"),
        argument=lambda word: _argument(word, VENDOR_NAME),
        page=re.compile(r"(?:packagist\.org/packages|shields\.io/packagist/v)/([\w.-]+/[\w.-]+)"),
        manifests=(("composer.json", project_files.composer_names),),
        likely=lambda owner, name: [f"{owner}/{name}"],
        own_part=lambda name: name.rsplit("/", 1)[-1],
        languages=("PHP",),
    ),
    Registry(  # a pom.xml names its parents and plugins too
        "maven",
        declared=(
            re.compile(r"<groupId>([\w.-]+)</groupId>\s*<artifactId>([\w.-]+)</artifactId>"),
            re.compile(r"(?:implementation|api|classpath)[\s(]+[\"']([\w.-]+):([\w.-]+)[:\"']"),
        ),
        page=re.compile(r"(?:/artifact|shields\.io/maven-central/v)/([\w.-]+)/([\w.-]+)"),
        likely=lambda _owner, _name: [],  # the group cannot be guessed
        own_part=lambda name: name.rsplit(":", 1)[-1],
        languages=("Java", "Kotlin", "Scala"),
    ),
    Registry(
        "hex",
        declared=(re.compile(r"\{:(\w+),\s*\"[~>=<\s]*\d"),),  # {:jason, "~> 1.4"}
        page=re.compile(r"(?:hex\.pm/packages|shields\.io/hexpm/v)/(\w+)"),
        manifests=(("mix.exs", hex_pub.mix_names),),
        likely=_likely_with_underscores,
        own_share=True,
        languages=("Elixir", "Erlang"),
    ),
    Registry(
        "pub",
        commands=(r"(?:flutter|dart)\s+pub\s+add",),
        valued=_options("--sdk --git-url --git-ref --git-path --path --hosted-url --directory -C"),
        argument=_pub_argument,
        block=hex_pub.pub_dependencies,
        page=re.compile(
            r"(?:pub\.dev/packages|pub\.dartlang\.org/packages|shields\.io/pub/v)/(\w+)"
        ),
        manifests=(("pubspec.yaml", hex_pub.pub_names),),
        likely=_likely_with_underscores,
        own_share=True,
        languages=("Dart",),
        downloads=("https://pub.dev/api/packages/{}/score", ("downloadCount30Days",)),
    ),
)
REGISTRIES: dict[str, Registry] = {registry.name: registry for registry in _ALL}
OF_LANGUAGE: dict[str, Manager] = {  # main language of a repository: where it publishes
    language: registry.name for registry in _ALL for language in registry.languages
}
