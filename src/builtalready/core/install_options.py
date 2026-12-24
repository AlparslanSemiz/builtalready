"""Options of install commands whose next word is a value, not a package (pure; used by
`ownership.readme_names`). They are kept per ecosystem: `-f` is `--find-links <url>` for pip and
`--force` for npm. Options that name a package (`npx -p`, `uvx --from`, `uv run --with`) are left
out on purpose. The pip and uv lists follow their `--help`."""

from collections.abc import Iterator

VALUED: dict[str, frozenset[str]] = {
    ecosystem: frozenset(options.split())
    for ecosystem, options in {
        "npm": "--prefix --registry --tag --omit --include --cpu --os --libc --install-strategy"
        " --before --cache --filter -F --dir -C --cwd",
        "pypi": "-r --requirement --requirements -c --constraint --constraints --build-constraint"
        " -e --editable -i --index-url --extra-index-url --index --default-index --index-strategy"
        " -f --find-links -t --target --prefix --root --src --only-binary --no-binary --platform"
        " --python-platform --python-version --implementation --abi --progress-bar --proxy --cert"
        " --client-cert --trusted-host --timeout --retries --log --report --cache-dir"
        " --upgrade-strategy --exists-action --root-user-action --keyring-provider --use-feature"
        " --use-deprecated -C --config-setting --config-settings --global-option --install-option"
        " -p --python -m --group -G --extra --extras -E --optional --rev --tag --branch --marker"
        " --script --package --project --directory --env-file --config-file --resolution"
        " --prerelease --link-mode --exclude-newer --suffix --pip-args --source",
        "cargo": "--version --vers --git --branch --tag --rev --path --features -F --registry"
        " --index --root --target --target-dir --bin --example --profile --config --color -j --jobs"
        " --manifest-path --package -p --rename",
        "rubygems": "--version -v --install-dir -i --bindir -n --source -s --trust-policy -P"
        " --platform --group -g --git --github --branch --ref --path --glob",
        "packagist": "--working-dir -d --repository --stability -s",
        "nuget": "--version -v --verbosity --framework -f --source -s --add-source --configfile"
        " --package-directory --tool-path -Version -Source -ProjectName",
        "pub": "--sdk --git-url --git-ref --git-path --path --hosted-url --directory -C",
    }.items()
}


def without_values(ecosystem: str, words: list[str]) -> Iterator[str]:
    """The words after an install command without the values of its options. Of joined short
    options the last one takes the value (`pip install -Ur requirements.txt`)."""
    valued, before = VALUED.get(ecosystem, frozenset()), ""
    for word in words:
        is_joined = before[:1] == "-" and before[1:].isalpha() and before not in valued
        if (f"-{before[-1]}" if is_joined else before) not in valued:
            yield word
        before = word
