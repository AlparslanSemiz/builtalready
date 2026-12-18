# Configuration

builtalready works without any configuration. A configuration file sets defaults for every search; environment variables
change everything else.

## Configuration file

Say once what holds for every search in a project: "we use Python on Linux, no copyleft licenses, this is our registry".

```toml
# builtalready.toml in the project
registry = "tools/registry.toml"        # your own registry; relative to this file
language = "Python"
platform = "Linux"
must = ["typed API"]
must_not = ["requires Docker"]
allow_licenses = ["MIT", "Apache-2.0", "BSD-3-Clause"]
refuse_licenses = ["copyleft"]
```

**Where.** Two files take part:

| File | Where |
|---|---|
| project | `builtalready.toml` in the working directory or above it; the search stops at the repository root (a directory with `.git`) and does not reach the home directory |
| user | `$XDG_CONFIG_HOME/builtalready/config.toml`, else `~/.config/builtalready/config.toml` |

`BUILTALREADY_CONFIG` names one file that replaces both; `BUILTALREADY_CONFIG=/dev/null` turns all files off. `builtalready status`
shows the files that take part.

**Order.** An option of the call beats an environment variable, which beats the project file, which beats the user file, which
beats the built-in default. The two files are merged key by key: a key in the project file replaces the same key of the user
file (a list too, so a project can drop a license rule of the user), the other keys of the user file stay. Conditions are added:
`--must` and `--must-not` of a call come first, then those of the files; a language or platform of the call (`--spec-json`)
replaces the file's. A call that should run without the files sets `BUILTALREADY_CONFIG=/dev/null`.

**Keys.** Conditions are checked by the judge, which runs in a deep search (`--deep`, or `BUILTALREADY_JUDGE=1`).

| Key | Value | What it does in a deep search |
|---|---|---|
| `registry` | path | [your own registry](registry.md), in every search and in `news`; `BUILTALREADY_REGISTRY` beats it |
| `language` | e.g. `Python` | the model is told; the condition "written in Python" is met by GitHub's language field (another language does not eliminate a tool, because GitHub names only one per repository) |
| `platform` | e.g. `Linux` | the model is told; the condition "runs on Linux" must be quoted |
| `must` | list of texts | conditions, each one proven by a quote |
| `must_not` | list of texts | exclusions: one that is proven eliminates a tool; their words stay out of search queries |
| `allow_licenses` | SPDX ids, or `copyleft`, `permissive` | one condition "licensed under MIT, Apache-2.0 or BSD-3-Clause", decided by GitHub's license field: another license eliminates a tool |
| `refuse_licenses` | the same | one exclusion "licensed under …": a tool with such a license is eliminated |

A quick search has no judge. There every key except `registry` is only listed, and the result says that the conditions were not
checked. If the call gives a spec itself (`--must`, `--must-not`, `--job`, `--form`, `--spec-json`), the defaults join it and the
model is told, but still nothing checks them.

License rules are checked by family, as GitHub's license field gives it: `GPL-2.0` stands for every GPL version, and the GPL
also covers the AGPL. An id whose family the check does not know (for example `BSL-1.0`) is an error, so that a rule never
pretends to work. A tool without a known license is judged by its README.

Every result that defaults took part in says so: a line above the table and the field `defaults` in the
[JSON output](json-output.md).

**Safety.** A project file can come with a cloned repository, so it is data from outside. It can set only the keys above; an
unknown key or a wrong type stops the run (exit code 2) and names the key, so a typo cannot pass silently. Its `registry` must lie
inside the project and is only ever read as TOML. A project file that belongs to another user is not read. A line on standard
error says when a project file is in effect. Exams and `--golden` read no configuration file, so measurements do not depend on
it. Left out on purpose: the environment variables below have no keys, because they change how the tool works, not what a
project needs.

## Environment variables

| Variable | Values | Effect |
|---|---|---|
| `BUILTALREADY_HOME` | path | directory of all local files (default: `~/.cache/builtalready`) |
| `BUILTALREADY_REGISTRY` | path | [your own registry](registry.md) |
| `BUILTALREADY_CONFIG` | path, `/dev/null` | the only configuration file; `/dev/null`: none |
| `BUILTALREADY_NO_MODEL` | `1` | never call a model, like `--no-model` |
| `BUILTALREADY_JUDGE` | `1`, `0` | judge in quick searches too, or never (default: in deep searches) |
| `BUILTALREADY_JUDGE_FAMILY` | `codex`, `claude` | only this family judges (default: preferably the one that did not search) |
| `BUILTALREADY_JUDGE_MODEL` | model name | Claude model of the judge (default: `sonnet`) |
| `BUILTALREADY_WEB` | `codex`, `claude`, `auto`, `both`, `0` | web search in quick searches too; `auto`: one family, the other as a fallback (default: `both` in deep searches) |
| `BUILTALREADY_RESERVE` | `0` | never ask the reserve model (Antigravity CLI) for suggestions |
| `BUILTALREADY_RELEVANCE` | `0` | no relevance check at the end of a quick search (it takes about 4 seconds) |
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

For experiments: `BUILTALREADY_WEB_MAP=1` gives the web search the addresses of matching lists, `BUILTALREADY_EXAM_WEB=1`
adds a web arm to exams.
