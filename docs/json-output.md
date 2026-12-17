# JSON output

The command line and this JSON are the interface of builtalready. The Python modules are not: they may change in any version.

`builtalready "<need>" --json` prints one object; `--in-house <name>` prints a list with one object per saved query. All texts
are cleaned of control characters. Adding a field is compatible; removing or renaming one is listed in the
[changelog](../CHANGELOG.md).

## Result

| Field | Type | Meaning |
|---|---|---|
| `query` | string | what was searched |
| `candidates` | list | ranked candidates, see below |
| `incomplete` | bool | something important was unavailable (exit code 3) |
| `incomplete_reasons` | list of strings | why |
| `sources_checked` | list of strings | sources that answered |
| `unavailable` | object | source or request → reason |
| `not_applicable` | object | source → why it cannot answer this query |
| `not_found` | list of strings | repositories that do not exist (404) |
| `unverified` | list of `{name, url}` | names that could not be checked |
| `neighbors` | list of strings | related topics that were searched as well |
| `registry_matches` | list of `{status, name, url, note}` | matches in [your own registry](registry.md) |
| `model` | string | note on the model step, empty if no model was used |
| `searches` | object | GitHub searches done and skipped |
| `spec`, `assumptions` | object, list | job, form, language, platform, `must`, `must_not`; what the model assumed |
| `web`, `models` | object | web search notes; which model family answered each step |
| `judge` | object | the verdict, see below; missing when no judge was asked for |

## Candidate

| Field | Meaning |
|---|---|
| `name`, `url` | `owner/name`, or the package name if there is no repository |
| `description`, `topics`, `language` | as given by the source |
| `stars`, `last_push`, `last_release`, `open_issues`, `archived` | activity |
| `license` | SPDX id, `none` or `NOASSERTION` |
| `usage`, `monthly_downloads`, `dependents` | how much it is used |
| `awesome`, `listed_in` | number of independent curated lists that mention it |
| `scorecard` | OpenSSF Scorecard, if deps.dev has one |
| `advisories` | ids of known vulnerabilities in the latest release (first candidates only) |
| `owner` | `organization` or `person` |
| `quality_notes` | warnings: archived, no license, no update for two years, no sign of use |
| `sources` | who found it |
| `recipes` | which need texts describe it (lists, tldr, Debian) |
| `moved_to` | the new name, if the repository moved |
| `in_registry` | its status in your registry |
| `judge` | label and one line from the judge |
| `evidence` | list of `{condition, state, quote, source}`: what proves (`met`) or breaks (`violated`) a condition; `source` is `readme`, `description`, `homepage or list` or `github` (language, license or topics, no quote) |

A value that is not known is `?` or missing. Nothing is made up.

## Judge

| Field | Meaning |
|---|---|
| `verdict` | `use`, `verify`, `partial`, `no-strong-candidate`, `inconclusive`, or null if the judge was asked but could not answer (the result is then incomplete) |
| `reason` | why there is no verdict, or why it is inconclusive |
| `counts`, `labels` | label per candidate: `fit`, `job_proven`, `partial`, `unknown`, `assumption_violated`, `eliminated` |
| `coverage` | how many candidates and conditions were judged |
| `details` | the first candidate: `proven`, `unknown`, `violated`, `verify` (what you should check), `exclusions_unknown`, `full_readme`, `risks`, `fit_but_neglected` (tools that fit but that nobody seems to use or maintain, when a well-used one leads) |
| `notes` | second look, judge family |
| `adapter`, `over_budget` | which model judged; number of GitHub searches skipped by the budget |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | complete |
| 1 | no source could be scanned |
| 2 | wrong usage |
| 3 | incomplete result; not the same as "no such tool" |
| 130, 143 | interrupted (Ctrl-C, SIGTERM); standard output then contains one line starting with `builtalready: INTERRUPTED` |
