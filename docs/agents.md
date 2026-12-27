# builtalready with coding agents

Coding agents write a new version of things that somebody already maintains. The plugin and the skill make them look first.

## First: the command and its catalogs

The plugin and the skill call the `builtalready` command. Install it, and build the local catalogs once (about 1.3 GB): without
them many good tools cannot be found, and the result says so in `hints`.

```sh
uv tool install "git+https://github.com/AlparslanSemiz/builtalready@v0.40.0"
builtalready setup
```

A quick search usually takes 20-60 seconds, a deep one 2-4 minutes. Allow a deep search 10 minutes or run it in the background:
on a busy machine it takes longer.

## Claude Code: take the plugin

```text
/plugin marketplace add AlparslanSemiz/builtalready
/plugin install builtalready@builtalready
```

It brings the skill and four hooks:

- **At the start of a session** it reminds the agent of the skill. Without that, an agent often forgets to search in small
  tasks (numbers below).
- **At the start of a subagent** that can write code it gives the same reminder; whether that makes subagents search more is not
  measured yet.
- **At the end of a turn** (and of a subagent's) that searched and noted no choice, it asks for `builtalready chose`, once
  per search; a subagent only about searches that its own tool calls contain; a session never about another session's. It
  covers searches by the command line and the MCP server in Claude Code.

The reminders at the start are a fixed text. The other two call the installed `builtalready` command; without it, or with the
history switched off, they do nothing. On Windows they need Git Bash, which Claude Code then uses by itself: PowerShell cannot
read these two commands.

## Other agents: the skill

[`skills/builtalready/SKILL.md`](../skills/builtalready/SKILL.md) teaches an agent when to search, how to read the result, and how
to assemble a project from existing parts. [`skills`](https://github.com/vercel-labs/skills) installs it for Codex, Cursor and
many others:

```sh
npx skills add AlparslanSemiz/builtalready -g     # DISABLE_TELEMETRY=1 turns its telemetry off
```

Agents that read the Agent Plugins format find `plugin.json` in the repository. An agent that has no hook at the start of a
session gets the reminder as a line in `AGENTS.md`, which is the weak form:

```text
Before you write code for a general ability (one that other projects need too), or plan a project or feature, use the
builtalready skill first, even if you already know a library or could write it quickly. Not for fixes, renaming, or logic that
only this project has.
```

## One project, nothing installed in a profile

```sh
builtalready init      # or: builtalready init path/to/project
```

It writes the skill to `.claude/skills/builtalready/SKILL.md` and adds the hooks of
[`hooks/hooks.json`](../hooks/hooks.json) to `.claude/settings.json`. Commit the two files and every clone has them. Claude
Code runs a project's hooks once the folder is trusted.

- Run it again after an update: it says `unchanged`, or replaces an older text of ours with the installed one.
- A hook counts as ours only when its command is exactly a text that builtalready ships or shipped; every other key and hook
  stays as it is, even one that mentions builtalready.
- It refuses an agent profile (`~/.claude` or `CLAUDE_CONFIG_DIR`: for a profile take the plugin), a link that leads out of
  the project folder, and settings that are not valid JSON, before it writes anything. A file it could not write means exit
  code 1.

## Agents without a shell: the MCP server

For Claude Desktop and some editors. Install the extra `mcp` and register the command
`builtalready mcp`:

```sh
uv tool install --force "builtalready[mcp] @ git+https://github.com/AlparslanSemiz/builtalready@v0.40.0"
claude mcp add builtalready -- builtalready mcp
```

It has three tools. `check_tool` looks at one repository (`name`, with `must` and `must_not`), like `builtalready check`. `find_existing_tools` takes the `need` in one line, `deep` (off unless given: also search the web and prove
the conditions) and the lists `must` and `must_not`, and returns the same JSON; a failed call is a tool error (`isError`). `note_choice` notes the `tool` that was
taken, for which `part`, and `why`.

An agent with a shell does not need the server. It is a way to search, not a reason to: registered alone, an agent with a shell
called it in 0 of 9 small tasks.

## Permissions, privacy and cost

- **Permission.** Claude Code asks before a new command. To let it search without asking, add `"Bash(builtalready:*)"` to
  `permissions.allow` in `.claude/settings.json`. That also allows its other commands: `setup` builds the local
  indexes, `init` writes agent files into a project, and `news --output FILE` replaces that file. Leave it out if you want to
  see every call.
- **Privacy.** The need goes to GitHub, npm, crates.io and Hacker News, and to the model provider whose CLI you are logged in to. Tell your
  agent to describe the job in general words, without customer names, internal project names or secrets.
  [What is sent where](../SECURITY.md#what-it-sends).
- **Cost.** There is no paid service behind it, but a search uses the limits of your Codex or Claude subscription: a quick one asks
  for a few short answers, a deep one for several long ones. `--no-model` uses none.

## What it changes

The same model got the same request in two empty folders, once with the skill and once without; the request never mentioned
existing tools. These are a few runs with one model: an example, not a measurement.

| Request | Without the skill | With the skill |
|---|---|---|
| Plan an invoice app for an office: upload, read supplier, date and amount, search, weekly e-mail | a new Django application around OCR and queue libraries, with its own upload, worker, search page, review screen and field extraction | [paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) and [invoice2data](https://github.com/invoice-x/invoice2data), plus 300-500 lines for the amount and the e-mail |
| Plan a tool that checks, builds and publishes Markdown documentation | its own link checker, page renderer and templates around smaller libraries | [lychee](https://github.com/lycheeverse/lychee), hunspell, MkDocs or Zensical, rsync and watchdog, plus the code that connects them |
| Plan online booking for a school with eight teachers | a new Django application | [Easy!Appointments](https://github.com/alextselegidis/easyappointments), plus a theme and perhaps a reminder script of 100 lines |
| Add retries and a cache of one hour to a small script | 74 lines, both written by hand | 29-31 lines with [requests-cache](https://github.com/requests-cache/requests-cache) and urllib3's own retry |

Small coding tasks are harder than plans, because an agent thinks that it can write them quickly. How often an agent searched
in nine small tasks for which a well-known library does most of the work, one run each:

| What the agent had | Searched |
|---|---|
| nothing, or the MCP server alone | 0 of 9 |
| the skill in the project and a reminder line in `CLAUDE.md` | 2 of 9 |
| the MCP server and a reminder line in `CLAUDE.md` | 3 of 9 |
| the two files of `builtalready init` | 8 of 9 |
| the plugin | 9 of 9 |

In three more tasks where a search would be wrong (a bug fix, a rename, a changed text) none of them searched. A hidden check
ran every result on hard cases:

| The same nine tasks | Without the plugin | With the plugin |
|---|---|---|
| took a library | 0 | 9 |
| own code per task, median (all nine together) | 49 lines (538) | 13 lines (114) |
| passed the hidden check | 9 | 9 |
| time per task, median | 14 s | 40 s |

The code written by hand passed every hard case too: what the search saved here is code to maintain, not mistakes.
[Details and limits](measurements.md#agents-with-and-without-the-plugin).
