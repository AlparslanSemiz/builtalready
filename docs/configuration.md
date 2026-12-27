# Configuration

builtalready works without any configuration. A configuration file sets defaults for your searches; environment variables
change everything else.

## Configuration file

Say once what holds in a project: "we use Python on Linux, no copyleft licenses, this is our registry". The registry works
in every search; the rest is checked in a deep search and only listed in a quick one, which warns about a license that breaks the rules.

```toml
# builtalready.toml in the project: closed values only
registry = "tools/registry.toml"        # your own registry; relative to this file
language = "Python"
platform = "Linux"
allow_licenses = ["MIT", "Apache", "BSD"]
refuse_licenses = ["copyleft"]
```

```toml
# ~/.config/builtalready/config.toml: your own file may also hold free-text conditions
must = ["typed API"]
must_not = ["requires Docker"]
```

**Where.** Two files take part:

| File | Where |
|---|---|
| project | `builtalready.toml`: inside a git repository in the working directory or above it, up to the repository root (a directory with `.git`); outside any repository only in the working directory itself |
| user | `$XDG_CONFIG_HOME/builtalready/config.toml`, else `~/.config/builtalready/config.toml` |

`BUILTALREADY_CONFIG` names one file that replaces both; `BUILTALREADY_CONFIG=/dev/null` turns all files off. The `private` words of your user file count in every case. `builtalready status`
shows the files that take part.

**Order.** An option of the call beats an environment variable, which beats the project file, which beats the user file, which
beats the built-in default. The two files are merged key by key: a key in the project file replaces the same key of the user
file (a list too), the other keys of the user file stay. Conditions and
`refuse_licenses` are added: `--must` and `--must-not` of a call come first, then those of the files; a language or platform of the call
(`--spec-json`) replaces the file's. A call that should run without the files sets `BUILTALREADY_CONFIG=/dev/null`.

**Keys.** Conditions are checked by the judge, which runs in a deep search (`--deep`, or `BUILTALREADY_JUDGE=1`).

| Key | Value | What it does in a deep search |
|---|---|---|
| `registry` | path; in a project file a relative path of letters, digits, `.`, `_` and `-` (parts separated by `/`, at most 200 characters) | [your own registry](registry.md), in every search and in `news`; `BUILTALREADY_REGISTRY` beats it |
| `language` | one word: letters, digits, `+ # . -`, e.g. `Python`, `C++`, `Node.js` | the model is told; the condition "written in Python" is met by GitHub's language field (another language does not eliminate a tool, because GitHub names only one per repository) |
| `platform` | `Linux`, `macOS`, `Windows`, `BSD`, `Android` or `iOS` | the model is told; the condition "runs on Linux" must be quoted |
| `must` | list of texts; not in a project file | conditions, each one proven by a quote |
| `must_not` | list of texts; not in a project file | exclusions: one that is proven eliminates a tool; their words stay out of search queries |
| `private` | list of texts; not in a project file | in every search and `check`: a need, condition or name that contains one of these words is refused before anything is sent, also to a model; case, spaces and hyphens do not matter |
| `allow_licenses` | license families, see below | one condition "licensed under MIT, Apache or BSD": a tool whose license GitHub names and that is not among them is eliminated |
| `refuse_licenses` | the same | one exclusion "licensed under …": a tool with such a license is eliminated |

A quick search has no judge. There every key except `registry` is only listed, and the result says that the conditions were not
checked; only a tool whose known license contradicts the license rules gets a warning in its row. If the call gives a spec itself (`--must`, `--must-not`, `--job`, `--form`, `--spec-json`), the defaults join it and the
model is told, but still nothing else checks them.

**Licenses** are named by family, because GitHub's license field is checked by family: `MIT`, `Apache`, `BSD`, `ISC`,
`Unlicense`, `Zlib`, `0BSD`, `CC0`, `WTFPL`, `MPL`, `EPL`, `LGPL`, `GPL`, `AGPL`, `EUPL`, and `permissive` (MIT to WTFPL in this
list) or `copyleft` (GPL, LGPL, AGPL, EUPL). A family covers every version (`GPL` is GPL-2.0 and GPL-3.0, `MIT` also MIT-0).
Refusing `GPL` refuses `AGPL` too; allowing `GPL` does not allow `AGPL`. Anything else (`GPL-2.0`, `MIT-0`, `BSL-1.0`) is an
error, so that no rule pretends to be more exact than the check. A tool with a license outside the families (BSL-1.0,
CC-BY-4.0) meets a refusal and breaks an allow list. A license condition, from a file or typed in a call ("MIT license", "not
GPL"), is decided from GitHub's license field; where GitHub names none, from the record of the tool's own confirmed package, unless the
license file has terms of its own. No README quote and no topic proves or breaks it. Without either, the condition stays open and is listed among the points to check; it
never eliminates the tool. A condition that only mentions a license ("detects GPL dependencies") is proven like any other,
by the tool's text.

Every result that defaults took part in says so: a line above the candidates and the field `defaults` in the
[JSON output](json-output.md).

**Safety.** A project file comes with a cloned repository, so it is data from outside. Its `must` and `must_not` would reach the
model prompts as if you had written them, and a stranger's sentence must not stand there; so a project file may set only closed
values (registry, a language word, a platform, license families), and free-text conditions are read only from your own file or
the one you name with `BUILTALREADY_CONFIG`. An unknown key, a wrong type or a free-text key in a project file stops the run (exit
code 2) and names the key, so a typo cannot pass silently; so does a file that cannot be read. A project file that is a link is
refused; one that belongs to another user or lies in another user's directory is not read (a note says so). On Windows the
owners are not checked (there is no owner id to compare), so there a project file of another user is read; the other checks
hold. Its `registry` must
lie inside the folder of the file, is not a link itself, is only ever read as TOML, and is read without its `[[sources]]`, so a repository cannot add
lists that every search scans; its tools and in-house parts stay. Their status and notes (for example "rejected: too slow") come
from the project and are only shown: they do not move or remove a candidate. A line on standard error says when a project file
is in effect. Exams and `--golden` read no configuration file, so measurements do not depend on it. Left out on purpose: the
environment variables below have no keys, because they change how the tool works, not what a project needs.

## Environment variables

| Variable | Values | Effect |
|---|---|---|
| `BUILTALREADY_HOME` | path | directory of all local files (default: `$XDG_CACHE_HOME/builtalready`, else `~/.cache/builtalready`) |
| `BUILTALREADY_REGISTRY` | path | [your own registry](registry.md) |
| `BUILTALREADY_CONFIG` | path, `/dev/null` | the only configuration file; `/dev/null`: none |
| `BUILTALREADY_NO_MODEL` | `1` | never call a model, like `--no-model` |
| `BUILTALREADY_JUDGE` | `1`, `0` | judge in quick searches too, or never (default: in deep searches) |
| `BUILTALREADY_JUDGE_FAMILY` | `codex`, `claude` | only this family judges (default: preferably the one that did not search) |
| `BUILTALREADY_JUDGE_MODEL` | model name | Claude model of the judge (default: `sonnet`) |
| `BUILTALREADY_WEB` | `codex`, `claude`, `auto`, `both`, `0` | web search in quick searches too; `auto`: one family, the other as a fallback (default: `both` in deep searches) |
| `BUILTALREADY_RESERVE` | `0` | never ask the reserve model (Antigravity CLI) for suggestions |
| `BUILTALREADY_RELEVANCE` | `0` | no relevance check at the end of a quick search (it takes about 4 seconds), and none before the judge of a deep search, which then reads up to 60 candidates instead of at most 30 |
| `BUILTALREADY_HUBS` | `0` | ignore the index of curated lists |

Single files can live elsewhere; `builtalready status` shows where each one is.

| Variable | File |
|---|---|
| `BUILTALREADY_CATALOG` | catalog |
| `BUILTALREADY_FRESH_CATALOG` | fresh catalog |
| `BUILTALREADY_REPOSITORIES` | repositories of the frozen dump, source of both catalogs |
| `BUILTALREADY_HUB_INDEX` | index of curated lists |
| `BUILTALREADY_NEEDS` | need texts |
| `BUILTALREADY_EMBEDDINGS` | embedding index |
| `BUILTALREADY_EXAM_HISTORY` | exam history |
| `BUILTALREADY_HISTORY` | your searches and choices; `/dev/null` keeps none |
| `BUILTALREADY_CACHE` | cache |
| `BUILTALREADY_WEB_CACHE` | cached web answers (default: inside the cache) |

`BUILTALREADY_DEBUG=1` prints where an unexpected error happened, for a bug report: a search goes on without the source that
failed, so the result has only a short note about it. The output holds paths of your computer, with your user name: remove
them before you post it.

For experiments: `BUILTALREADY_WEB_MAP=1` gives the web search the addresses of matching lists, `BUILTALREADY_EXAM_WEB=1`
adds a web arm to exams.

## Search by meaning

With the extra `embeddings` (`uv tool install "builtalready[embeddings] @ git+https://github.com/AlparslanSemiz/builtalready@v0.43.0"`)
and `builtalready setup --embeddings` it also searches by meaning: a quick search gets more candidates for the model to check, and
when no model is free the index takes its place. `builtalready status` says when the index is there but the extra is not.

## Removing it

1. `uv tool uninstall builtalready`.
2. Its data, 1 to 1.5 GB, is in one folder: `~/.cache/builtalready` (`builtalready status` shows where, if you moved it). It also
   holds your search history. Delete the folder.
3. Your own defaults, if you wrote any: `~/.config/builtalready/config.toml`.
4. In Claude Code: `/plugin uninstall builtalready@builtalready`. In a project where you ran `builtalready init`: delete
   `.claude/skills/builtalready` and the hooks in `.claude/settings.json` whose command names `builtalready`.
