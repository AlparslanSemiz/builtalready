# builtalready

[![ci](https://github.com/AlparslanSemiz/builtalready/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AlparslanSemiz/builtalready/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/AlparslanSemiz/builtalready/blob/main/LICENSE)

**Do not build what already exists. Find it, take it, make it better.**

Most of what a new project needs has been built, tested and maintained by somebody. The hard part is finding it, and telling
a good tool from an abandoned one. So the same parts are written again and again, now faster than ever by coding agents.

builtalready is the step before you write code. Say what you need:

```console
$ builtalready "parse human readable dates in python"
Does the job, by its name and description:
 1  scrapinghub/dateparser     ★ 2,869 · BSD-3-Clause · pushed 2026-12-23
    python parser for human readable dates
    47,228,100/month · 4,343 dependents · 3 lists · released 2026-11-17 · described in debian
    dateparser (pypi, its own manifest)
 2  bear/parsedatetime         ★ 712 · Apache-2.0 · pushed 2026-12-25
    Parse human-readable date/time strings
    25,560,073/month · 9,677 dependents · 1 list · released 2026-12-22 · described in debian
    parsedatetime (pypi, its own manifest)
 …
 5  KoffeinFlummi/Chronyk      ★ 337 · MIT · pushed 2019-12-08
    A Python 3 library for parsing human-written times and dates
    150/month · 13 dependents · 1 list · released 2015-08-02
    ! no update for 2 years
```

Stars, license and last push; downloads a month and repositories that depend on it; curated lists that name it; then the package
to install and what proves that it belongs to the project.

Then decide with facts:

1. **Take it** if it does the job: the result names the license, how alive it is, who uses it, and the package that really belongs
   to it.
2. **Improve or adapt it** if it does most of the job: contribute the missing piece, or fork it if the license allows that.
3. **Write only what is left.** If nothing fits, you know that you looked.

**Why not just ask a model?** For most needs a good model already knows a fitting name: of 128 needs drafted for an exam, only 2
stumped both models that were asked. What a model cannot know is today's state. builtalready checks that the project exists and is
the one that was meant, whether it is alive and used, which package really installs it, under which license, and in deep mode it
backs each condition with a quote from the tool's own text, for you to check. If you only want a famous name, a web search is faster.

It searches GitHub, package registries, a local catalog of 1.4 million repositories, about 900 curated lists and, in deep mode,
the web. It is made for people and for [coding agents](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/agents.md), needs no API key and sends no telemetry of its own.

> **Status: alpha.** The command line and the JSON output may still change between 0.x versions.
> See the [changelog](https://github.com/AlparslanSemiz/builtalready/blob/main/CHANGELOG.md) and the [roadmap](https://github.com/AlparslanSemiz/builtalready/blob/main/ROADMAP.md).

## Install

macOS, Linux or Windows, with Python 3.12+ and [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/AlparslanSemiz/builtalready@v0.20.0
builtalready setup       # once: local catalogs, about 1.3 GB; usable after 2 minutes (--dry-run: what and where)
builtalready status      # what is there, what is missing
builtalready "csv diff viewer for the terminal"
```

Only the first line is needed. It installs this release; a newer one is listed under
[releases](https://github.com/AlparslanSemiz/builtalready/releases). builtalready is not on PyPI yet: a package with this name
there is not ours. To install the signed file with the tested dependency versions instead:
[SECURITY.md](https://github.com/AlparslanSemiz/builtalready/blob/main/SECURITY.md). To try it without installing:
`uvx --from git+https://github.com/AlparslanSemiz/builtalready@v0.20.0 builtalready "…"`. A few things work differently on Windows:
[platforms](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/platforms.md).

To update: run the first line again with the new version, and in Claude Code `claude plugin update builtalready@builtalready`. Use
0.20.0 or later: earlier versions have [known security problems](https://github.com/AlparslanSemiz/builtalready/blob/main/SECURITY.md).

To remove it with its data: [the steps](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/configuration.md#removing-it).

Each of these makes the results better:

| What | Why |
|---|---|
| `gh auth login` | 5,000 GitHub requests an hour instead of 60 |
| [Codex CLI](https://github.com/openai/codex) or [Claude Code](https://claude.com/claude-code), logged in | turns a sentence into good search terms, suggests tools, searches the web, judges candidates |
| [Antigravity CLI](https://antigravity.google), logged in | suggests terms and tools when both others have reached their limits |
| `builtalready setup` | finds tools that GitHub's own search misses. The index of curated lists takes another 30 minutes in the same run; you can search meanwhile |

With the extra `embeddings` (`uv tool install "builtalready[embeddings] @ git+https://github.com/AlparslanSemiz/builtalready@v0.20.0"`) and
`builtalready setup --embeddings` it also searches by meaning: a quick search gets more candidates for the model to check,
and when no model is free the index takes its place. `builtalready status` says when the index is there but the extra is not.

builtalready works without any of them and says what is missing, but a login to Codex or Claude makes a clear difference: without a
model, describe the need in a few keywords rather than in a sentence (see [how good it is](#how-good-is-it)). It never needs an API key and calls no paid service;
models run only through the official CLIs you are already logged in to.

## Use

**Quick search** (usually 20-60 seconds), before any new file, module or script:

```sh
builtalready "csv diff viewer for the terminal"
builtalready "csv diff viewer for the terminal" --json
```

Quotes are optional for a plain need of several words. A model helps with two or more search terms; one term (`tmux`, but
also "retry library for python", where only "retry" says something) is a name search, and the result says so. In a terminal you get the first 10 candidates as a list. The headings
("Does the job", "Does a part of it") come from the model's look at names and descriptions; a line with `!` is a warning.
The third line of a candidate is about use: downloads a month, repositories that depend on it, curated lists that name it
("3 lists"), whether Debian describes it, and the package to install with what confirms it ("its own manifest": the
repository itself names this package).

`--table` prints the Markdown table with every column there too; a pipe or a file always gets it. `--all` shows every
candidate. `NO_COLOR=1` turns bold and yellow off. `--starred` also looks through your own GitHub stars, `--area game` through
the curated lists of one area of your [registry](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/registry.md).

A quick search does not check conditions such as "without Docker"; it says so, and `--deep` looks for the proof. A language word
(`python`, `rust`, `go`, …) limits the searches with your own words, on GitHub and in the catalogs, to that language
(`javascript` also keeps TypeScript); the other sources and the model's queries can still bring tools in another one.

**Deep search** (usually 2-4 minutes; allow 10 on a busy machine), before you build on something:

```sh
builtalready --deep "feature flag service with SDKs, self-hosted"
builtalready --deep --job "error tracking" --must "works with Sentry SDKs" --must-not "requires Kafka"
```

Deep mode turns your sentence into a job, conditions and exclusions, searches the web with both model families, reads the
READMEs and lets a judge check every condition. (On Windows only Codex can search the web; without it the result says so.) A condition counts as met only if it can be quoted from the tool's
README, its documentation or homepage or a curated list, or read from GitHub's own fields. The verdict is one of `use`, `verify`, `partial`,
`no-strong-candidate` or `inconclusive`, with the risks of the first candidate: known vulnerabilities, no license, archived,
heavy prerequisites. `use` can still leave an exclusion open ("without X" that no text mentions); the first line then says
"NOT PROVEN".

**The right package name.** A package can claim any repository. builtalready asks the repository first (its manifest, the install
commands in its README) and then checks that the registry points back. This proves that both belong together, not that the
code is safe: builtalready does not look for malware.

**Defaults for a project.** A `builtalready.toml` in the repository says once what holds there: language, platform,
allowed or refused licenses and your own registry; your own file can add conditions in words. The registry works in
every search; the rest is checked in a deep search and only listed in a quick one, which marks a license that breaks the rules ([configuration](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/configuration.md)).

Other commands: `builtalready chose <name>` and `builtalready history` (a local record of what you searched and took, to see
how often a search helps), `builtalready status` (data files and access), `builtalready news` (new tools of the week),
`builtalready exam <file>` (measure the hit rate on your own questions). `builtalready --help` lists all options,
`builtalready help <command>` explains one command, and `builtalready find <word>` searches for a word that is a command.

## With coding agents

An agent that writes code quickly rarely looks whether the code exists. In Claude Code the plugin changes that.
Install the command first (above); the plugin only calls it:

```text
/plugin marketplace add AlparslanSemiz/builtalready
/plugin install builtalready@builtalready
```

It brings [a skill](https://github.com/AlparslanSemiz/builtalready/blob/main/skills/builtalready/SKILL.md) that says when to search, how to read the result and how to assemble a
project from existing parts, a reminder at the start of every session, and a question at the end of a turn that
searched but noted no choice. In nine small tasks for which a library does most
of the work, the same model (Claude Sonnet, December 2026, plugin 0.7) got:

| | Without the plugin | With the plugin |
|---|---|---|
| searched, and took a library | 0 of 9 | 9 of 9 |
| own code per task, median | 49 lines | 13 lines |
| passed a hidden check of hard cases | 9 of 9 | 9 of 9 |
| time per task, median | 14 s | 40 s |

In three tasks where a search would be wrong (a bug fix, a rename, a changed text) it did not search. One run each: an
example, not a proof. It shows what the plugin changes; a prompt that says "look for a library first" was not compared.

For Codex, Cursor and others: `npx skills add AlparslanSemiz/builtalready -g`. For one project, without a plugin:
`builtalready init`. For agents without a shell: an MCP server. [All ways, and what they change](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/agents.md).

## How good is it?

Measured with sealed exams: questions by someone who had not seen the tool's output, limits written down before the run, most
of them about lesser-known tools (everybody finds the famous ones). One author wrote each set; the notes do not record
whether that was a person or a model, and needs worded by a model would favour a tool that asks one.

| Exam | Right tool in the top 10 | 95 % interval |
|---|---|---|
| Quick search, a full sentence (version 0.7.0) | 43 of 45, in the top 3: 40 | 85-99 % |
| of these, the model itself had named the tool | 35 of 45 | 64-87 % |
| The same sentences without any model (`--no-model`) | 14 of 45, in the top 3: 8 | 20-46 % |
| Deep search with conditions (0.2.0), second set after a fix; the first set gave 18 of 20 and missed its limit for the top 3 | 20 of 20; no tool in the top 3 that breaks a condition | 84-100 % |
| Deep search, obscure tools (0.2.0) | 29 of 40 | 57-84 % |
| Needs believed to have no tool (0.2.0) | wrongly said "use" in 1 of 30 | 1-17 % |

Asked directly for other, lesser-known tools, two models named a fitting one for 30 and for 28 of 30 needs. So a model already
knows most names. Not measured: builtalready against an agent that searches the web and GitHub by itself. What the search adds is whether the tool is alive and which package installs it. For 60
well-known projects the right install name is shown for 55, a wrong or partial one for 3, none for 2 (our own list, not a
sealed exam; before a fix in 0.14.0 it was 50, 10 and 0). The right name came first for 48; lesser-known projects were not measured.

The version is the one that was measured; the sets are sealed, so a number is not measured again for every release.

It does not find everything: new tools that nobody has written about yet are the common misses. It never claims that a tool
does not exist; the strongest negative answer is "no strong candidate".
[How it is measured](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/evaluation.md) ·
[all results, with the missed limits](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/measurements.md).

## Similar tools

Found with builtalready itself in December 2026; read in their own words, not tested side by side.

| Tool | What it does differently |
|---|---|
| [github-build-or-reuse](https://github.com/ghspain/github-build-or-reuse) | An agent skill without a program: the agent searches GitHub and vets candidates by a checklist. Nothing to install |
| [reuse-before-build](https://github.com/Ai-Eastern/reuse-before-build), [network-reuse-protocol](https://github.com/RenatusPang/network-reuse-protocol) | Agent skills without a program too; reuse-before-build also looks for code to reuse inside your own project, which builtalready does not |
| [fossick](https://github.com/Lipdog/fossick-mcp) | An MCP server that searches GitHub, PyPI and npm live and can also read files and search code in any repository |
| [RepoRadar](https://github.com/Panther114/RepoRadar) | A web application with its own database and a local re-ranker |
| [legwork](https://github.com/kumarganduri/legwork) | Finds a tool for a task, scans it for malware and runs it in a sandbox: for using a tool once, not for building on it |
| [libraries.io](https://github.com/librariesio/libraries.io), [awesome lists](https://github.com/sindresorhus/awesome) | Directories to browse. builtalready reads about 900 such lists |

builtalready is for the decision before you build: it backs your conditions with quotes, says what it could not check, and
publishes how often it is right.

## What leaves your machine

Your query goes to GitHub, Hacker News, npm, crates.io and, if you use a model, to that model's provider; in a deep
search, or one with `--must`, the conditions of your configuration files go to the model too, and names in them to GitHub's code search. Names of candidates, packages and
images go to GitHub, ecosyste.ms, deps.dev and the package and image registries, and a deep search opens their homepages. No
project files are sent and there is no telemetry; GitHub sees your `gh` login. `--no-model` keeps your words away from any
model. Details: [SECURITY.md](https://github.com/AlparslanSemiz/builtalready/blob/main/SECURITY.md).

## Documentation

[Coding agents](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/agents.md) · [Platforms](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/platforms.md) · [Architecture](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/architecture.md) · [Testing](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/testing.md) · [JSON output](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/json-output.md) · [Your own registry](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/registry.md) ·
[Configuration](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/configuration.md) · [Data sources and licenses](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/data-sources.md) ·
[Evaluation](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/evaluation.md) · [Contributing](https://github.com/AlparslanSemiz/builtalready/blob/main/CONTRIBUTING.md)

## Who makes it

A young project: started in December 2026, one maintainer, who uses it every day, and no known users outside yet. Most of the code was written with Claude and reviewed by separate agents; tests, exams and
measurements decide what goes in. Reports of missed tools and pull requests are welcome:
[Contributing](https://github.com/AlparslanSemiz/builtalready/blob/main/CONTRIBUTING.md).

## License

[MIT](https://github.com/AlparslanSemiz/builtalready/blob/main/LICENSE): use it, change it, share it; keep the copyright notice. Parts by others are in the
[third-party notices](https://github.com/AlparslanSemiz/builtalready/blob/main/THIRD_PARTY_NOTICES.md).
