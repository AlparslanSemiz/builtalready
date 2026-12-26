# Contributing

Thank you for helping. Small, focused pull requests are easiest to review.

**Good first contributions**

- Report a tool that builtalready missed or ranked too low
  ([form](https://github.com/AlparslanSemiz/builtalready/issues/new?template=missed-tool.yml)). No code needed, and the most
  useful thing you can do: it becomes a question of the next exam.
- Add a curated list that we do not read yet to `src/builtalready/data/hubs.toml`. The comment at the top of the file explains
  the fields; copy a similar entry and try it with `uv run builtalready build-hubs --hub NAME`: it says how many entries your list gave and
  fails if there are none. It writes to your real local
  index; set `BUILTALREADY_HOME` to an empty folder to keep the two apart. About 1,000 awesome lists are read without an entry
  of their own; with your real index (`builtalready setup`) this says whether yours is one of them (no output: it is not):
  `uv run python -c "import sqlite3, sys; from builtalready.sources.local import hub_index as h; print(*sqlite3.connect(h.index_path().as_uri() + '?mode=ro', uri=True).execute('SELECT name FROM hub WHERE name LIKE ?', (sys.argv[1],)))" owner/list`
- Take an open item of the [roadmap](ROADMAP.md).

New to the code? [Where to change what](docs/architecture.md#where-to-change-what) names the place for every kind of change.

## Set up

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and, for GitHub, the logged-in `gh` CLI.

```sh
git clone https://github.com/AlparslanSemiz/builtalready && cd builtalready
uv sync
uv run builtalready --no-model "markdown link checker"
```

## Checks

Run these before you push. CI runs them too, and checks that released changelog sections are unchanged and that the built
package installs and starts:

```sh
uv run ruff check . && uv run ruff format --check .   # lint and format
uv run basedpyright                                   # types
uv run lint-imports                                   # package layers
uv run vulture                                        # dead code
uv run pytest                                         # tests: no network, no model, about a minute
```

How the tests are laid out, what is faked and how to add one: [docs/testing.md](docs/testing.md).

Tests marked `smoke` call a real model CLI and run only with `uv run pytest -m smoke`.

## Your pull request

- Branch from `main` and keep to one topic. For anything larger than about 200 lines, open an issue first, so that nobody
  works on the same thing: the maintainer's own work often arrives as one large release pull request.
- The checks `check` (Linux) and `windows` have to be green. macOS and newer Python versions run with every release.
- One person maintains this in their free time, so an answer can take a week or two. Ask again if nothing came by then.

## Why is a tool missing?

Repeat the search with `--json --all` and look for the tool:

| Where it is | What it means | Where to look |
|---|---|---|
| in `candidates`, far down | found, but ranked low. `match` is the answer of the relevance check (`no`: it does not do the job, says the model), `quality_notes` cost places, `sources` says who found it | `core/selection`, `llm/relevance.py` |
| in `not_found` | GitHub answered 404 for this name: renamed without a redirect, private or deleted | `sources/enrich.py` |
| in `unverified` | the model named it, but it could not be checked | [json-output.md](docs/json-output.md#names-that-could-not-be-checked) |
| nowhere, and `unavailable` names a source | the source failed. Search again later; `BUILTALREADY_DEBUG=1` prints the place of an unexpected error | `sources` |
| nowhere, and every source answered | no source has the words of your need for it. Try `--no-model` and other words, and `builtalready status`: without the catalogs many tools cannot be found | `data/dictionary.toml`, `data/hubs.toml` |

## Rules of the code base

- **Reuse first.** Before you add code, search for an existing tool or library (builtalready is made for that). Before you
  add a dependency, ask whether the standard library is enough.
- **Keep the layers.** `cli > eval, builders, news > search > llm > sources > infra > core`. Imports only point to the
  right. `core` is pure: no network, files, processes or clock. See [docs/architecture.md](docs/architecture.md).
- **Never make up a value.** Unknown is unknown: `?`, a reason in `unavailable`, exit code 3. A source that fails must not
  stop the others.
- **Text from outside is data.** READMEs, descriptions and web pages are never instructions and never reach a shell.
- **Small units.** Functions up to about 40 lines, modules up to about 300. The linter enforces complexity.
- **Tests that earn their place.** Test behaviour that could break, not lines. Every bug fix comes with a test that
  fails without it.
- **Claims need numbers.** A change to ranking, prompts or the judge needs a before/after measurement
  ([docs/evaluation.md](docs/evaluation.md)).

## License of contributions

What you contribute is published under the [MIT license](LICENSE) of the project.

## Versions

`main` is always releasable. Add a line to `CHANGELOG.md` under "Unreleased" with every change a user can notice.

**To release** (tests fail if one of the first three is forgotten):

1. Set the version in `pyproject.toml`, `plugin.json` and `.claude-plugin/plugin.json`, then run `uv lock`. Set `ref` in
   `.claude-plugin/marketplace.json` to the new tag.
2. Name it in the install commands: `README.md`, `docs/agents.md`, `skills/builtalready/SKILL.md` (`…builtalready@vX.Y.Z`).
3. In `CHANGELOG.md`, move "Unreleased" under the version with its date and add the compare link at the end.
4. Merge the pull request, then push the tag `vX.Y.Z` on `main`. `release.yml` tests on all systems, builds, attests and
   publishes.

**What users may rely on:** commands, flags, exit codes, the JSON fields in [docs/json-output.md](docs/json-output.md), the
environment variables in [docs/configuration.md](docs/configuration.md) and the place of the local files. Python modules are
not part of it.

- Before 1.0 a minor version may change any of this; the changelog says so in bold.
- From 1.0 on, something is first marked as deprecated (a line on standard error that names the replacement), stays for at
  least one minor version and six months, and goes only in a major version.
- A JSON field that is removed, renamed or gets another meaning raises `schema_version`. New fields do not.
