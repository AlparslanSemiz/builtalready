# builtalready

**Find the existing open-source tool before you write your own.**

You describe what you need. builtalready searches GitHub, package registries, a local catalog of 1.5 million repositories,
about 900 curated lists and, in deep mode, the web. It returns a ranked list with the facts you need to decide:
what the tool does, who uses it, how alive it is, its license, and which of your conditions are proven.

It is made for people and for coding agents: the same command prints a table or JSON.

```console
$ builtalready "find broken links in markdown files"
$ builtalready --deep "self-hosted uptime monitor with alerts to Matrix, must not need Docker"
```

> **Status: alpha.** The command line and the JSON output may still change between 0.x versions.
> See the [changelog](CHANGELOG.md) and the [roadmap](ROADMAP.md).

## Install

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv tool install git+https://github.com/AlparslanSemiz/builtalready     # permanent command
uvx --from git+https://github.com/AlparslanSemiz/builtalready builtalready "…"   # run without installing
```

Optional, but each one makes the results better:

| What | Why |
|---|---|
| `gh auth login` | 5,000 GitHub requests an hour instead of 60 |
| [Codex CLI](https://github.com/openai/codex) or [Claude Code](https://claude.com/claude-code), logged in | turns a sentence into good search terms, suggests tools, searches the web, judges candidates |
| `builtalready setup` | builds the local data files (about 1.1 GB, 30 minutes; needs the `build` extra) |

builtalready works without any of them and says what is missing. It never needs an API key and calls no paid service;
models run only through the official CLIs you are already logged in to.

## Use

**Quick search** (10-30 seconds), before any new file, module or script:

```sh
builtalready "csv diff viewer for the terminal"
builtalready "csv diff viewer for the terminal" --json
```

**Deep search** (2-4 minutes), before you build on something:

```sh
builtalready --deep "feature flag service with SDKs, self-hosted"
builtalready --deep --job "error tracking" --must "works with Sentry SDKs" --must-not "requires Kafka"
```

Deep mode turns your sentence into a job, conditions and exclusions, searches the web with both model families, reads the
READMEs and lets a judge check every condition. A condition counts as met only if it can be quoted from the tool's
README, its homepage or a curated list, or read from GitHub's own fields. The verdict is one of `use`, `verify`, `partial`, `no-strong-candidate` or `inconclusive`. The judge is still experimental:
switch it on with `BUILTALREADY_JUDGE=1`.

Other commands: `builtalready status` (data files and access), `builtalready news` (new tools of the week),
`builtalready exam <file>` (measure the hit rate on your own questions). `builtalready --help` lists all options.

### With coding agents

[`skills/builtalready/SKILL.md`](skills/builtalready/SKILL.md) teaches an agent when to search, how to read the result, and how to
assemble a project from existing parts. Copy the folder to `~/.claude/skills/` (Claude Code) or point your agent's
instructions to it.

## How good is it?

Measured on questions written by someone who did not see the tool's output. Numbers are for lesser-known tools on
purpose; everybody finds the famous ones.

| Setting | Right tool in the top 10 |
|---|---|
| Quick search, a full sentence, 45 tools | 30 |
| Quick search, 2-6 words, same 45 tools | 23 |
| Web search of deep mode, 40 obscure tools | 33 (a model's memory alone: 11) |
| Deep search, 20 needs with conditions | 18 |

It does not find everything. New tools that nobody has written about yet, and tools with an empty README, are the
common misses. builtalready never claims that a tool does not exist; the strongest negative answer is "no strong
candidate". [docs/evaluation.md](docs/evaluation.md) explains the method.

## What leaves your machine

Your query goes to GitHub, Hacker News, npm, crates.io and, if you use a model, to that model's provider. Candidate
names go to GitHub, ecosyste.ms and deps.dev. Nothing about you or your project is sent, there is no telemetry, and the
user agent is neutral. `--no-model` keeps your words away from any model. Details: [SECURITY.md](SECURITY.md).

## Documentation

[Architecture](docs/architecture.md) · [JSON output](docs/json-output.md) · [Your own registry](docs/registry.md) ·
 [Data sources and licenses](docs/data-sources.md) ·
[Evaluation](docs/evaluation.md) · [Contributing](CONTRIBUTING.md)
