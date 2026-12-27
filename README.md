# builtalready

[![ci](https://github.com/AlparslanSemiz/builtalready/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AlparslanSemiz/builtalready/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/AlparslanSemiz/builtalready/blob/main/LICENSE)

**Do not build what already exists. Find it, take it, make it better.**

Most of what a new project needs has been built, tested and maintained by somebody. The hard part is finding it, and telling
a good tool from an abandoned one. So the same parts are written again and again, now faster than ever by coding agents.

builtalready is the step before you write code. Say what you need:

```console
$ builtalready "carousel component for React"
Start here: davidjerleke/embla-carousel
- install: npm install embla-carousel-react
- why: does the job, going by its name and description; 135M downloads/month · 504k dependents · 2 lists · MIT · last push 2026-12-25
- if it does not fit: nolimits4web/swiper, akiran/react-slick

Does the job, by its name and description:
 1  davidjerleke/embla-carousel   ★ 8,708 · TypeScript · MIT · pushed 2026-12-25
    A lightweight carousel library with fluid motion and great swipe precision.
    135M downloads/month · 504k dependents · in 2 curated lists · released 2025-04-04
    package: embla-carousel-react (npm, confirmed) · embla-carousel (npm, confirmed)
 …
 4  rcbyr/keen-slider             ★ 5,011 · TypeScript · MIT · pushed 2026-01-22
    The HTML touch slider carousel with the most native feeling you will get.
    1.3M downloads/month · 12k dependents · in 3 curated lists · released 2023-07-05
    package: keen-slider (npm, confirmed)
    ! last release 3 years ago
```

Stars, license and last push; downloads a month and repositories that depend on it; curated lists that name it; then the package
to install and what proves that it belongs to the project.

Then decide with facts:

1. **Take it** if it does the job: the result names the license, how alive it is, who uses it, and the package that really belongs
   to it.
2. **Improve or adapt it** if it does most of the job: contribute the missing piece, or fork it if the license allows that.
3. **Write only what is left.** If nothing fits, you know that you looked.

**Why not just ask a model?** Because a model knows names, not today's state. builtalready checks that the project exists and is the
one that was meant, whether it is alive and used, which package really installs it and under which license. In deep mode it backs
each condition with a quote from the tool's own text, for you to check. If you only want a famous name, a model or a web search is
faster.

It searches GitHub, package registries, a local catalog of 1.4 million repositories, about 900 curated lists and, in deep mode,
the web. It is made for people and for [coding agents](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/agents.md), needs no API key and sends no telemetry of its own.

> **Status: alpha.** The command line and the JSON output may still change between 0.x versions.
> See the [changelog](https://github.com/AlparslanSemiz/builtalready/blob/main/CHANGELOG.md) and the [roadmap](https://github.com/AlparslanSemiz/builtalready/blob/main/ROADMAP.md).

## Install

macOS, Linux or Windows, with git and [uv](https://docs.astral.sh/uv/), which also fetches Python 3.12 or later if you have none:

```sh
uv tool install git+https://github.com/AlparslanSemiz/builtalready@v0.46.0
builtalready setup       # once: local catalogs, about 1.3 GB; usable after 2 minutes (--dry-run: what and where)
builtalready status      # what is there, what is missing
builtalready "csv diff viewer for the terminal"
```

No uv yet? macOS and Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`; Windows: `winget install --id=astral-sh.uv -e`.
Only the first line above is needed; without `setup` a search is slower and finds less. builtalready is not on PyPI yet: a package with this
name there is not ours.

- **For a team:** the command above is not covered by the signature of a release; install the signed file with the tested dependency versions instead,
  [four commands](https://github.com/AlparslanSemiz/builtalready/blob/main/SECURITY.md#install-the-checked-file)
- **Try it without installing:** `uvx --from git+https://github.com/AlparslanSemiz/builtalready@v0.46.0 builtalready "…"`
- **Update:** run the first line again with the number of the newest [release](https://github.com/AlparslanSemiz/builtalready/releases), and in
  Claude Code `claude plugin update builtalready@builtalready`. Use 0.46.0 or later: earlier versions have
  [known security problems](https://github.com/AlparslanSemiz/builtalready/blob/main/SECURITY.md).
- **"Command not found":** `uv tool update-shell`, then open a new terminal
- **On Windows** [a few things](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/platforms.md) work differently
- **Remove it with its data:** [the steps](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/configuration.md#removing-it)

Optional, each makes the results better:

| What | Why |
|---|---|
| `gh auth login` | 5,000 GitHub requests an hour instead of 60 |
| [Codex CLI](https://github.com/openai/codex) or [Claude Code](https://claude.com/claude-code), logged in | turns a sentence into good search terms, suggests tools, searches the web, judges candidates |
| [Antigravity CLI](https://antigravity.google), logged in | suggests terms and tools when both others have reached their limits |
| `builtalready setup` | finds tools that GitHub's own search misses. The index of curated lists takes another 30 minutes in the same run; you can search meanwhile |

builtalready works without any of them and says what is missing, but a login to Codex or Claude makes a clear difference: without a
model, describe the need in a few keywords rather than in a sentence (see [how good it is](#how-good-is-it)). It never needs an API key and calls no paid service;
models run only through the official CLIs you are already logged in to.

## Use

**Quick search** (usually 20-60 seconds), before any new file, module or script:

```sh
builtalready "csv diff viewer for the terminal"
builtalready "csv diff viewer for the terminal" --json
```

Say what the tool should do in at least two specific words ("retry http requests", not only "retry"): then a model helps with the
search. A single word is looked up as a name.

**One tool that you already have in mind** (a few seconds; with conditions about a minute):

```sh
builtalready check sharkdp/bat       # or a package: check vite-imagetools
builtalready check animir/node-rate-limiter-flexible --must-not "requires Redis"
```

It says whether the tool is alive, who uses it and which package is its own, and quotes what its own text says about each
condition. It compares nothing.

**How to read the list.** In a terminal you get the first 10 candidates as a list. The headings
("Does the job", "Does a part of it") come from the model's look at names and descriptions; a line with `!` is a warning. Under a heading the best match for your
words comes first, hardly used tools come last.
The third line of a candidate is about use: downloads a month, repositories that depend on it, curated lists that name it
("3 lists"), whether Debian describes it, and the package to install ("confirmed": the
repository names it and the registry points back; `--table` says how it was proven).

`--table` prints the Markdown table with every column there too; a pipe or a file always gets it. `--all` shows every
candidate. `NO_COLOR=1` turns bold and yellow off. `--starred` also looks through your own GitHub stars, `--area game` through
the curated lists of one area of your [registry](https://github.com/AlparslanSemiz/builtalready/blob/main/docs/registry.md).

A quick search does not check conditions such as "without Docker"; it says so, warns if a tool's topics or description name what
you exclude, and puts such a tool behind the others. `--deep` looks for the proof.

A language word (`python`, `rust`, `go`, …) limits the searches with your own words, on GitHub and in the catalogs, to that language
(`javascript` also keeps TypeScript); the other sources and the model's queries can still bring tools in another one.

The block "Start here" names the first tool to look at, the command that installs it (only if the package
is signed or much used, otherwise the reason why there is none), why, and what to check first.

**Deep search** (usually 2-4 minutes; allow 10 on a busy machine), before you build on something:

```sh
builtalready --deep "feature flag service with SDKs, self-hosted"
builtalready --deep --job "error tracking" --must "works with Sentry SDKs" --must-not "requires Kafka"
```

Deep mode turns your sentence into a job, conditions and exclusions, searches the web with both model families, reads the
READMEs and lets a judge check every condition. (On Windows only Codex can search the web; without it the result says so.) A condition counts as met only if it can be quoted from the tool's
README, its documentation or homepage or a curated list, or read from GitHub's own fields. The verdict is one of `use`, `verify`, `partial`,
`no-strong-candidate` or `inconclusive`, with the risks of the first candidate: known vulnerabilities, no license, archived,
heavy prerequisites. For one tool (`check`) it looks like this (shortened):

```console
$ builtalready check jsvine/pdfplumber --must "extracts tables from PDFs"
jsvine/pdfplumber  https://github.com/jsvine/pdfplumber
In short: active, well known or much used, no warnings
license    MIT
last push  2026-11-21
use        76M downloads/month · 52k dependents · 1 list
packages   pdfplumber (pypi, its README, unsigned)
- met: extracts tables from PDFs: "Higher-level, customizable methods for extracting text and tables." (readme)
install:   pip install pdfplumber
```

What you exclude ("without X") is often not mentioned in any text. The verdict is then `verify` and names what to check
yourself.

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

Of 45 needs in a full sentence, the right tool was in the first ten for 43. Without a model it was 14 of 45. In a deep search with conditions it was right in 20
of 20 after a fix (18 before it), and it wrongly said "use" in 1 of 30 needs that are believed to have no tool.

These are small sets, not measured again for every release. The model alone had named the right tool in 35 of the 45 needs, and nobody
has compared builtalready with an agent that searches the web by itself. For 60 well-known projects the right install name is
shown for 57 (our own list, not a sealed exam).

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

Your query goes to GitHub, Hacker News, npm, crates.io and, if the Claude or Codex command line is logged in, to that model's provider, with both often to both (Google only if the Antigravity command line is installed and both fail; `BUILTALREADY_RESERVE=0` stops that); in a deep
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
