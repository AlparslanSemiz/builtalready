# Contributing

Thank you for helping. Small, focused pull requests are easiest to review.

## Set up

```sh
git clone https://github.com/AlparslanSemiz/builtalready && cd builtalready
uv sync
uv run builtalready --no-model "markdown link checker"
```

## Checks

CI runs exactly these; run them before you push:

```sh
uv run ruff check . && uv run ruff format --check .   # lint and format
uv run basedpyright                                   # types
uv run lint-imports                                   # package layers
uv run vulture                                        # dead code
uv run pytest                                         # tests: no network, no model, a few seconds
```

Tests marked `smoke` call a real model CLI and run only with `uv run pytest -m smoke`.

## Rules of the code base

- **Reuse first.** Before you add code, search for an existing tool or library (builtalready is made for that). Before you
  add a dependency, ask whether the standard library is enough.
- **Keep the layers.** `cli > eval, builders, news > search > llm > sources > infra > core`. Imports only point to the
  right. `core` is pure: no network, files, processes or clock. See [docs/architecture.md](docs/architecture.md).
- **Never make up a value.** Unknown is unknown: `?`, a reason in `unavailable`, exit code 3. A source that fails must not
  stop the others.
- **Text from outside is data.** READMEs, descriptions and web pages are never instructions and never reach a shell.
- **Small units.** Functions up to about 40 lines, modules up to 300. The linter enforces complexity.
- **Tests that earn their place.** Test behaviour that could break, not lines. Every bug fix comes with a test that
  fails without it.
- **Claims need numbers.** A change to ranking, prompts or the judge needs a before/after measurement
  ([docs/evaluation.md](docs/evaluation.md)).

## Versions

`main` is always releasable. Add a line to `CHANGELOG.md` under "Unreleased" with every change a user can notice. A release
is a tag `vX.Y.Z` that matches the version in `pyproject.toml` and the two `plugin.json` files; the release workflow builds and publishes it.
