# builtalready

**Find the existing open-source tool before you write your own.**

You describe what you need. builtalready searches GitHub, package registries, a local catalog of 1.4 million repositories,
about 900 curated lists and, in deep mode, the web. It returns a ranked list with the facts you need to decide:
what the tool does, who uses it, how alive it is, its license, which of your conditions are proven, and the name of the
package that really belongs to it.

It is made for people and for coding agents: the same command prints a readable list in a terminal, a Markdown
table into a pipe or file, and JSON with `--json`.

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
| [Antigravity CLI](https://antigravity.google), logged in | suggests terms and tools when both others have reached their limits |
| `builtalready setup` | local data files (about 1 GB, 1.4 GB with `--embeddings`). The catalogs are there after 2 minutes; the index of curated lists takes another 30, and you can search meanwhile |

With the extra `embeddings` (`uv tool install "builtalready[embeddings] @ git+https://github.com/AlparslanSemiz/builtalready"`) and
`builtalready setup --embeddings` it also searches by meaning: a quick search gets more candidates for the model to check,
and when no model is free the index takes its place. `builtalready status` says when the index is there but the extra is not.

builtalready works without any of them and says what is missing. It never needs an API key and calls no paid service;
models run only through the official CLIs you are already logged in to.

### Platforms

macOS and Linux are supported. On Windows (PowerShell, no WSL) the search, `setup`, `status` and `history` work,
and the test suite (MCP server included) passes there before every release. What does not work on Windows:

- Claude gets no web tools, because there is no sandbox for it (as on Linux until the bubblewrap sandbox is verified); the
  web search of `--deep` runs with Codex only.
- A model CLI installed as a `.cmd` file (npm) only gets arguments that `cmd.exe` cannot read as commands. Codex passes;
  Claude and Antigravity pass JSON on their command line and need their `.exe` builds (Claude's native installer).
- A time box or Ctrl-C ends a model CLI with the processes it started, but not a process whose parent has already ended:
  Windows finds descendants only through their running parents.
- The model CLIs themselves have not been tried on Windows yet, because the test machines have no login.

[WSL 2](https://learn.microsoft.com/windows/wsl/install) runs everything as on Linux. `builtalready status` says what is
missing on Windows.

## Use

**Quick search** (about 22 seconds), before any new file, module or script:

```sh
builtalready "csv diff viewer for the terminal"
builtalready "csv diff viewer for the terminal" --json
```

Quotes are optional for a plain need of several words. In a terminal you get the first 10 candidates as a list (here three,
as an example). The headings come from the model's look at names and descriptions; a line with `!` is a warning:

```
Does the job, by its name and description:
 1  scrapinghub/dateparser  ★ 2,869 · BSD-3-Clause · pushed 2026-12-17
    python parser for human readable dates
    48,569,577/month · 4,343 dependents · 3 lists · released 2026-11-17 · described in debian
    dateparser (pypi, its own manifest)
 2  Pastalikek65/dateoxide  ★ 0 · MIT · pushed 2026-12-07
    Fast, low-memory multilingual natural-language date parser in Rust (PyO3) — drop-in accelerator…
    2,771/month · 0 dependents · released 2026-11-27
    dateoxide (pypi, its own manifest) · dateoxide-core (cargo, its README)
Does a part of it:
 3  dateutil/dateutil       ★ 2,639 · license unclear · pushed 2026-10-21
    Useful extensions to the standard Python datetime features
    6 lists · python-dateutil (pypi, its own manifest)
    ! unclear license
```

`--table` prints the Markdown table with every column there too; a pipe or a file always gets it. `--all` shows every
candidate. `NO_COLOR=1` turns bold and yellow off.

A quick search does not check conditions such as "without Docker"; it says so, and `--deep` proves them. A language word
(`python`, `rust`, `go`, …) limits the searches with your own words, on GitHub and in the catalogs, to that language
(`javascript` also keeps TypeScript); the other sources and the model's queries can still bring tools in another one.

**Deep search** (2-4 minutes), before you build on something:

```sh
builtalready --deep "feature flag service with SDKs, self-hosted"
builtalready --deep --job "error tracking" --must "works with Sentry SDKs" --must-not "requires Kafka"
```

Deep mode turns your sentence into a job, conditions and exclusions, searches the web with both model families, reads the
READMEs and lets a judge check every condition. A condition counts as met only if it can be quoted from the tool's
README, its documentation or homepage or a curated list, or read from GitHub's own fields. The verdict is one of `use`, `verify`, `partial`,
`no-strong-candidate` or `inconclusive`, with the risks of the first candidate: known vulnerabilities, no license, archived,
heavy prerequisites.

**What to install.** A package can claim any repository, and the most downloaded package of a large project is often an
inner part of it. builtalready asks the repository first (its manifest, the install commands in its README) and then checks
that the registry points back. On 44 repositories it had not seen before, the most downloaded package was the right one for
31 and this rule for 39; after fixing the causes of the misses 43, and one marked as not confirmed.

**Defaults for a project.** A `builtalready.toml` in the repository says once what holds there: language, platform,
allowed or refused licenses and your own registry; your own file can add conditions in words. The registry works in
every search; the rest is checked in a deep search and only listed in a quick one ([configuration](docs/configuration.md)).

Other commands: `builtalready chose <name>` and `builtalready history` (a local record of what you searched and took, to see
how often a search helps), `builtalready status` (data files and access), `builtalready news` (new tools of the week),
`builtalready exam <file>` (measure the hit rate on your own questions). `builtalready --help` lists all options.

### With coding agents

[`skills/builtalready/SKILL.md`](skills/builtalready/SKILL.md) teaches an agent when to search, how to read the result, and how to
assemble a project from existing parts. [`skills`](https://github.com/vercel-labs/skills) installs it for Claude Code, Codex,
Cursor and many others:

```sh
npx skills add AlparslanSemiz/builtalready -g     # DISABLE_TELEMETRY=1 turns its telemetry off
```

The repository is also a plugin: in Claude Code `/plugin marketplace add AlparslanSemiz/builtalready`, then
`/plugin install builtalready@builtalready`; other agents read `plugin.json` (Agent Plugins format). **In Claude Code take the
plugin:** it also reminds the agent of the skill at the start of every session, and without that it often forgets to search in
small tasks (numbers below). At the end of a turn that searched and noted no choice, it asks for `builtalready chose`: at
most twice per search, at two different turns (a subagent once, only about searches its own tool calls contain; a session
never about another session's). It covers searches by the command line and the MCP server in Claude Code. The hook calls the installed
`builtalready`; without it, or with the history switched off, it does nothing.

**Agents without a shell** (Claude Desktop, some editors) can use the MCP server. Install the extra and register the command
`builtalready mcp`:

```sh
uv tool install --force "builtalready[mcp] @ git+https://github.com/AlparslanSemiz/builtalready"
claude mcp add builtalready -- builtalready mcp
```

It has two tools, `find_existing_tools` and `note_choice`, and returns the same JSON. An agent with a shell does not need it,
and the server is a way to search, not a reason to: registered alone, an agent with a shell called it in 0 of 9 small tasks,
and with a reminder line in the project's `CLAUDE.md` in 3 of 9 (the plugin: 9 of 9).

**What it changes.** The same model got the same request in two empty folders, once with the skill and once without; the
request never mentioned existing tools.

| Request | Without the skill | With the skill |
|---|---|---|
| Plan an invoice app for an office: upload, read supplier, date and amount, search, weekly e-mail | a new Django application around OCR and queue libraries, with its own upload, worker, search page, review screen and field extraction | [paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) and [invoice2data](https://github.com/invoice-x/invoice2data), plus 300-500 lines for the amount and the e-mail |
| Plan a tool that checks, builds and publishes Markdown documentation | its own link checker, page renderer and templates around smaller libraries | [lychee](https://github.com/lycheeverse/lychee), hunspell, MkDocs or Zensical, rsync and watchdog, plus the code that connects them |
| Plan online booking for a school with eight teachers | a new Django application | [Easy!Appointments](https://github.com/alextselegidis/easyappointments), plus a theme and perhaps a reminder script of 100 lines |
| Add retries and a cache of one hour to a small script | 74 lines, both written by hand | 29-31 lines with [requests-cache](https://github.com/requests-cache/requests-cache) and urllib3's own retry |

Without the skill no search happened. With it, the agent searched in all three plans. Small coding tasks are harder, because an
agent thinks that it can write them quickly. Five tasks that the skill text had not been tuned on (Excel export, cron times,
phone numbers, a news feed, search with typing mistakes), one run each, on a machine with 200 other skills:

| | Searched first | Searched for a typo fix (it should not) |
|---|---|---|
| Skill alone | 2 of 5 | no |
| Plugin: skill and reminder | 5 of 5 | no |

**One project, nothing installed in a profile.** A reminder line in the project's `CLAUDE.md` is not enough: with the skill
in the project and the reminder as such a line, an agent searched in 2 of 9 small tasks. The same sentence works when a hook
prints it at the start of the session, and a project can carry that hook in its own files. In the project's folder run:

```sh
builtalready init      # or: builtalready init path/to/project
```

It writes the skill to `.claude/skills/builtalready/SKILL.md` and adds the hooks of [`hooks/hooks.json`](hooks/hooks.json)
to `.claude/settings.json`. A hook counts as ours only when its command is exactly a text that builtalready ships or
shipped; every other key and hook stays as it is, even one that mentions builtalready. Run it again after an update: it
says `unchanged`, or replaces an older text of ours with the installed one. It refuses an agent profile (`~/.claude` or
`CLAUDE_CONFIG_DIR`: for a profile take the plugin), a link that leads out of the project folder, and settings that are
not valid JSON, before it writes anything; a file it could not write means exit code 1. Commit the two files and every
clone has them. With these two files and no plugin the
agent opened the skill in 9 of 9 tasks and ran a search in 8, and did neither in 3 tasks where a search would be wrong.
Claude Code runs a project's hooks once the folder is trusted; the hooks call the installed `builtalready`. An agent that has
no hook at the start of a session gets only the line in `AGENTS.md`, the weak form:

```text
Before you write code for a general ability (one that other projects need too), or plan a project or feature, use the
builtalready skill first, even if you already know a library or could write it quickly. Not for fixes, renaming, or logic that
only this project has.
```

These are a few runs with one model: an example, not a measurement.

**How much code it saves.** Twelve further small tasks, one run each in fresh folders, with and without the plugin; the
requests never mention libraries. For nine of them a well-known library does most of the work (recurring dates, time zones,
URL slugs, IBAN checks, version ranges, `.gitignore` rules, CSV with odd quoting, HTML to text, money formats); for three,
searching would be wrong (a bug fix, a rename, a changed text). A hidden check ran every result on the hard cases.

| Nine tasks with a fitting library | Without the plugin | With the plugin |
|---|---|---|
| searched before writing | 0 | 9 |
| took a library | 0 | 9 |
| own code per task, median (all nine together) | 49 lines (538) | 13 lines (114) |
| passed the hidden check | 9 | 9 |
| time per task, median | 14 s | 40 s |

In the three other tasks neither run searched, and all six results were right. The code written by hand passed every hard
case too: what the search saved here is code to maintain, not mistakes. [Details and limits](docs/evaluation.md#agents-with-and-without-the-plugin).

## How good is it?

Measured once (17 December 2026, the code that became 0.2.0), with questions written by someone who did not see the tool's
output and with limits written down before the run. Most questions ask for lesser-known tools; everybody finds the famous
ones.

| Sealed exam | Result | Limit |
|---|---|---|
| Quick search, a full sentence, 45 tools | right tool in the top 10: 35, top 3: 32 | 27, 20 |
| The same with 0.7.0 and 45 other tools | top 10: 43, top 3: 40 | 36, 34 |
| Quick search, a few words, same tools | top 10: 31 | 15 |
| Deep search, 40 obscure tools | top 10: 29 | 24 |
| Deep search, 20 needs with conditions | top 10: 20, top 3: 18, a tool that breaks a condition in the top 3: 0 | 18, 16, 2 |
| Deep search, 30 needs believed to have no tool | wrong "use": 1 | 2 |

For 20 everyday needs ("back up a Linux server to S3", "python retry backoff") the first result was a well-known, fitting
tool 17 times, in quick and in deep searches. The developer of builtalready wrote these questions, so count them as a hint,
not as proof.

An earlier version missed one limit of an exam with conditions; the cause was fixed and a new exam written. It does not
find everything: new tools that nobody has written about yet are the common misses. builtalready never claims that a tool
does not exist; the strongest negative answer is "no strong candidate". [docs/evaluation.md](docs/evaluation.md) explains
the method.

## Similar tools

Found with builtalready itself in December 2026; read in their own words, not tested side by side.

| Tool | What it does differently |
|---|---|
| [github-build-or-reuse](https://github.com/ghspain/github-build-or-reuse) | An agent skill without a program: the agent searches GitHub and vets candidates by a checklist. Nothing to install, every run costs more of the agent's time |
| [fossick](https://github.com/Lipdog/fossick-mcp) | An MCP server that searches GitHub, PyPI and npm live and can also read files and search code in any repository |
| [RepoRadar](https://github.com/Panther114/RepoRadar) | A web application with its own database and a local re-ranker |
| [legwork](https://github.com/kumarganduri/legwork) | Finds a tool for a task, scans it for malware and runs it in a sandbox: for using a tool once, not for building on it |
| [libraries.io](https://github.com/librariesio/libraries.io), [awesome lists](https://github.com/sindresorhus/awesome) | Directories to browse. builtalready reads about 900 such lists |

builtalready is for the decision before you build: it proves your conditions with quotes, says what it could not check, and
publishes how often it is right.

## What leaves your machine

Your query goes to GitHub, Hacker News, npm, crates.io and, if you use a model, to that model's provider; in a deep
search, or one with `--must`, the conditions of your configuration files go to the model too. Names of candidates, packages and
images go to GitHub, ecosyste.ms, deps.dev and the package and image registries, and a deep search opens their homepages. No
project files are sent and there is no telemetry; GitHub sees your `gh` login. `--no-model` keeps your words away from any
model. Details: [SECURITY.md](SECURITY.md).

## Documentation

[Architecture](docs/architecture.md) · [JSON output](docs/json-output.md) · [Your own registry](docs/registry.md) ·
[Configuration](docs/configuration.md) · [Data sources and licenses](docs/data-sources.md) ·
[Evaluation](docs/evaluation.md) · [Contributing](CONTRIBUTING.md)
