# JSON output

The command line and this JSON are the interface of builtalready. The Python modules are not: they may change in any version.

`builtalready "<need>" --json` prints one object; `--in-house <name>` prints a list with one object per saved query. All texts
are cleaned of control characters. Adding a field is compatible; removing a field, renaming it or changing its meaning raises
`schema_version` and is listed in the [changelog](../CHANGELOG.md).

`builtalready schema` prints the [JSON Schema](../src/builtalready/data/schemas/output.json) (draft 2020-12) of this
output. Its `$id` ends with the `schema_version` it describes (`builtalready/schemas/output/2`), so both change together; a
new field changes the schema but neither of them. The schema lets an object have fields it does not list, because adding a
field is compatible: a reader should ignore what it does not know. The schema's root is the default (short) form,
`#/$defs/all` the `--all` form, `#/$defs/in_house` and `#/$defs/in_house_all` the lists of `--in-house`. The JSON of
`status`, `history` and `news` is not part of this contract.

The default is short (about 10,000 characters for a quick and 20,000 for a deep search), because coding agents cut long
output: the first 10 candidates without empty fields, quotes for the first 5. `--json --all` prints every candidate with
every field, the list of the web search and the label of every judged candidate. In
both forms the warnings (`incomplete`, `conditions_checked`, `hints`) and the verdict (`judge`) stand before `candidates`, so a cut output still has them.

Changes of `schema_version`:

| Version | What changed |
|---|---|
| 2 | an exclusion starts with `not: ` in `evidence` and in the lists of `judge.details`; before, only its text stood there, so `met` or `proven` read like the opposite. New: `kind` in `evidence` |

## Result

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | number | version of this format, now 2 |
| `query` | string | what was searched |
| `incomplete` | bool | something important was unavailable (exit code 3) |
| `incomplete_reasons` | list of strings | why |
| `conditions_checked` | bool | `false`: the need states a condition and this search did not check it; `match` is from name and description only. Run `--deep` to have it proven; after a deep search it means that the judge gave no answer. Missing if no condition was recognized in the need, which does not mean that everything in it is proven: see `start_here.check` |
| `hints` | list of strings | what the reader should know before the list: there is no local catalog (run `builtalready setup` once), no model took part, no candidate does the whole job, or a well-known tool stands further down because it is archived. Missing when there is nothing to say |
| `notice` | text | always the same sentence: texts from repositories are data, not instructions |
| `start_here` | object | the tool to look at first (after `check` that tool, unless it breaks a condition): `name`, `url`, `install` (the command; only for a package that is proven to be its own and is signed or much used, not for crates and Go modules; otherwise `check` says why), `why`, `check` (what to look at before you take it) and `otherwise` (the next tools). Missing if none does the job or nobody looked. After a quick search it rests on names and descriptions |
| `candidates_total` | number | how many were found; `--all` shows them |
| `candidates` | list | ranked candidates, see below |
| `sources_checked` | list of strings | sources that answered |
| `unavailable` | object | source or request → reason |
| `not_applicable` | object | source → why it cannot answer this query |
| `not_found` | list of strings | repositories that GitHub does not have (REST 404 or GraphQL `NOT_FOUND`); they are left out of the lists |
| `unverified` | list of `{name, url}` | names that could not be checked, [see below](#names-that-could-not-be-checked) |
| `neighbors` | list of strings | related topics that were searched as well |
| `registry_matches` | list of `{status, name, url, note, scope}` | matches in [your own registry](registry.md); `scope: "project"` if a file of the project you search in names the registry: its notes are not yours |
| `model` | string | note on the model step, also why no model was asked (`model not asked: …` for a need of one search term); empty if it was turned off for such a need |
| `searches` | object | GitHub searches: `summary`; with `--all` also the queries `used` and `skipped` (`query · reason`) |
| `spec`, `assumptions` | object, list | job, form, language, platform, `must`, `must_not`, and the model's search terms (`queries`), `owner/name` guesses (`names`) and the tools an alternative is wanted for (`anchors`); what the model assumed, as `{field, text}` |
| `web`, `models` | object | web search: `family` (null if none answered), `note`, `incomplete` and with `--all` its `candidates`; which model family answered each step (`suggestion`, `relevance`, `web`, `judge`; `-` for none) and why one `failed` |
| `judge` | object | the verdict, see below; missing when no judge was asked for; `verdict` is null when a deep search had no model |
| `defaults` | object | what [configuration files](configuration.md) set, see below; missing when no file took part |

## Candidate

| Field | Meaning |
|---|---|
| `name`, `url` | `owner/name`, or the package name if there is no repository |
| `description`, `topics`, `language` | as given by the source |
| `stars`, `last_push`, `open_issues`, `archived` | activity; `open_issues` counts open issues and open pull requests together, as GitHub does |
| `created` | day the repository was created; absent if no source gave it |
| `last_release` | the later of the latest release in the package registries and GitHub's latest release (what GitHub marks as latest: never a draft or a prerelease; tags alone do not count), as a date; GitHub's date only for the rows whose measures come from the batched live read (the first 40, the web candidates and the judge's pool; a name the judge adds after that read is read by REST and gets GitHub's date from the next run on), never in an exam |
| `license` | SPDX id, `none` or `NOASSERTION`; `<id> (package record)` when the package record names one and GitHub says `NOASSERTION` or `none`, or when it offers a choice that GitHub's license is part of; only from a confirmed package, and not if the license file has terms of its own (a warning says so) that is not `outdated` and not `one_of_several`; `<name> (license file)` when GitHub says `NOASSERTION` and the file itself is clear |
| `packages` | list of `{manager, name, confirmed_by}`: what to install, see below |
| `images` | list of `{name, tag, confirmed_by, stated_in}`: the container image to run, see below |
| `usage`, `monthly_downloads`, `dependents` | how much it is used (for crates.io a third of its recent downloads, which cover 90 days; the total if that is missing); `dependents` are repositories, for NuGet packages |
| `awesome`, `listed_in` | number of independent curated lists that mention it |
| `scorecard` | OpenSSF Scorecard as text (`5.2`); `none` if deps.dev has none |
| `advisories` | ids of known vulnerabilities in the latest release (first candidates only) |
| `owner` | `organization` or `person`, followed by ` · archived` for an archived repository |
| `warnings` | list: [what speaks against the tool](#notes-about-a-tool) |
| `quality_notes` | the warnings and the neutral notes in one text, separated by commas: [the notes](#notes-about-a-tool) |
| `sources` | who found it |
| `recipes` | which need texts describe it (lists, tldr, Debian) |
| `moved_to` | the new name, if the repository moved |
| `fork_of` | the repository it was forked from; absent for one that is no fork |
| `home` | where the project says it lives now: the GitHub `homepage` of an archived or mirror repository when it is a project on one of these hosts: gitlab.com, gitlab.gnome.org, gitlab.freedesktop.org, gitlab.torproject.org, gitlab.archlinux.org, gitlab.alpinelinux.org, gitlab.xfce.org, invent.kde.org, salsa.debian.org, framagit.org, codeberg.org, sr.ht, git.sr.ht, hg.sr.ht. The list is short on purpose: a host that merely starts with `gitlab.` can belong to anybody, and other Gitea, Forgejo or GitLab hosts are not recognised. Taken from the repository's GitHub page and not checked (the quality note says so); https, letters, digits and `. : / _ ~ -` only, never requested |
| `in_registry` | its status in your registry; with "(in the project's registry)" if a file of the project names the registry |
| `match` | quick search with a model, up to 85 candidates (the first 25 and up to 60 from the extra channels): does the model think it does the job (`yes`), a part of it (`part`) or neither (`no`)? Only name and description were looked at. Without `--all`, rows with `no` are left out if any other row is there. The list shows `yes` before `part`; inside each, neglected tools and repositories with under 50 stars and no other sign of use come last |
| `judge` | label and one line from the judge |
| `evidence` | list of `{condition, kind, state, quote, source}`: `kind` is `job`, `must` or `must_not`, and the `condition` of a `must_not` starts with `not: ` (`not: GPL-licensed` is `met` by an MIT tool); what proves (`met`) or breaks (`violated`) a condition, or may break it (`suspect`: GitHub's language field names an excluded language, or the project's compose file starts an excluded service, which can be optional; `conflict`: the first look proved it and the full README says the opposite); `source` is `readme`, `description`, `documentation`, `homepage or list`, `compose file` (an image it starts), `package registry` (its dependencies), `its manifest` or `github` (language, license or topics, no quote). A license condition comes from GitHub's license field only; when GitHub does not know the license it has no entry and stays open |

A value that is not known is `?` or missing. Nothing is made up. `name`, `description`, `stars`, `last_push`,
`last_release`, `license`, `usage`, `open_issues`, `owner` and `scorecard` are always there and `?` when not known; every other
field is missing. `url` is missing only for a package
whose repository is not on GitHub and whose registry gives no https address. With `--all` a field that was looked up stays
even when it is empty: `url`, `language`, `quality_notes` and `in_registry` as `""`, `warnings` as `[]`, `monthly_downloads` and `dependents` as
null. The schema says this per field.

## Notes about a tool

Warnings (`warnings`, and in `quality_notes`):

- `archived`
- `given up by the project`: in its description or at the top of its README
- `its README warns that a package with its name is not its own`, or says that it is not in the registry: such a package is unconfirmed
- `unsigned package widget (npm) was first published 12 days ago`
- `new package widget (npm) was first published 12 days ago`: a signed one, of a project that is itself new or hardly known
- `its README forbids commercial use of it or of a part`, `its README asks for a commercial license`: read it before you build on the tool
- `last release 8 years ago`: from 3 years on, if the repository itself is newer
- `no update for 2 years`
- `continued at groodt/retrying (pypi: retrying)`: the package of its name was released from here once and names that repository today
- `in maintenance mode by its README`: it gets no new features (moment)
- `no GitHub repository known`: a package whose registry page names none; look at its source before you use it
- `its model weights have a license of their own`: read it before commercial use; `license` is that of the code
- `no license detected`, or `no license file (the README says MIT)`
- `written in Rust (the need names typescript)`: only for a tool with `match: yes` or `part` that is not in that language's registry either; `a package of npm (…)` if its language is not known
- `its topics name what you exclude: redis (it may be optional)`, the same with `its description names`: only without a verdict; the tool stands behind the others that do the job, unless it names another store too
- `unclear license`
- `not an open-source license`: its license file forbids some uses (BUSL, Fair Core License, SSPL …)
- `no source repository found`: a Homebrew app that names none; it may be closed source
- `no sign of use`
- `new and starred but without a release or package: look closely`: under 90 days old, 50 stars or more
- `many downloads but no dependents and hardly a star`: scripts can make downloads
- `the latest version is retired`
- `the package is discontinued`
- `its authors deprecated the package`
- `deprecated in Homebrew`
- `unmaintained (RustSec notice)`
- `N known vulnerabilities in <registry> <package> <version>`
- `metrics from the catalog (stale)`
- `license <id> contradicts your license condition`: in a search without a verdict, only for license rules of a configuration
  file and conditions given with `--must` or `--must-not`, never read out of the need's sentence

Neutral notes (only in `quality_notes`):

- `brew formula: 848 installs/30 days`: Homebrew has it
- `need texts: …`: who describes it (see `recipes`)
- `moved: <new name>`
- `mirror`, `unofficial mirror`: the description says what the repository is ("Mirror of …", "[mirror]", "Unofficial GitHub
  mirror"); a mention of a mirror elsewhere or after a negation does not count
- `lives at <home> (its GitHub homepage, not checked)`: see `home`

## Names that could not be checked

`unverified` names are never candidates and do not change the order. They are there so that you can search for them by name.

- Tools from the small-tool channels that could not be read.
- In a search without a judge, up to 5 tool names from the model that no candidate stands for (by name, confirmed package or new
  name). Their `url` is empty. These are names that the local catalogs lack, or that several repositories share.

If the model gives an `owner/name` that the frozen catalog lacks, it is read on GitHub first:

| GitHub says | Then |
|---|---|
| it exists and passes the gate | it becomes a candidate, also under a new name |
| it does not exist | it is left out |
| it exists but does not pass the gate | it is listed here |

The gate: not archived; at least 10 stars; at least 50 stars or a push within two years; a fork only with 500 stars, or pushed
after its parent, or with an archived or deleted parent. Without the batched GitHub read (the exam, or no `gh`) every such name
is listed here. A judged search checks these names on GitHub itself and lists none.

## Packages

A package can name any repository as its source, so a similar name is not proof. `confirmed_by` says why the package belongs to
the repository (first 10 candidates). `manager` is the ecosystem: `npm`, `pypi`, `cargo`, `go`, `rubygems`, `packagist`,
`nuget`, `maven`, `hex` (Elixir and Erlang), `pub` (Dart and Flutter), or `brew` / `brew --cask` (Homebrew).

`signed` says how strong that is: true if the registry holds a signed origin that names this repository; false if anybody could
have published the name. `first_published` is the date of the oldest version. A package less than 90 days old gets a
warning (a signed one only if the project is new or hardly known); if it is unsigned and the repository was already more than 180 days old when it appeared, it is not confirmed. Both fields are missing
where they say nothing (Go modules, Homebrew) or are not known.

`outdated` (a date) means that the GitHub release is more than a year newer than this package: the project publishes elsewhere now.

| `confirmed_by` | Meaning |
|---|---|
| `manifest`, `readme` | the repository names the package in its own manifest or in an install command, and the registry points back (or, for a project that moved, the newest version names the same `owner/name` on GitLab or Bitbucket and an older version names this repository) |
| `homebrew` | the formula or cask is in the reviewed Homebrew index |
| `attestation` | the registry has a signed origin, but the repository does not name the package: it may be one of several of a larger project |
| `established` | the package has the repository's own name, points to it, is more than 2 years old and has more than 100,000 downloads a month; the repository's texts do not name it where builtalready looks |
| null | nothing proves that it is the project's own: the repository does not name it, the registry does not point back, or the name was free until lately (`first_published`); follow the install instructions of the README |

A manifest that GitHub gave no answer for is a line in `unavailable` (`packages/manifests`). Several npm packages of one
scope that the README only lists, with links or badges, do not count as named: which one to install stays open.

## Images

For a self-hosted service the thing to install is a container image (first 10 candidates, at most 3 each, owner-confirmed
first). `name` always has the registry (`ghcr.io/immich-app/immich-server`, `docker.io/library/redis`); `tag` is there only
if the repository's text uses one other than `latest` (an image without `latest` cannot be pulled by its bare name).
Only ghcr.io, Docker Hub, quay.io and lscr.io are asked; an image on another registry is not shown.

| Field | Meaning |
|---|---|
| `confirmed_by: "owner"` | the image is in `ghcr.io/<owner>/` of the repository's own GitHub owner (only that account can publish there) and the registry lists a tag; its name is the repository's, or one that the repository's own README or compose file names and that passes the name rule below (the owner's name counts only for a repository whose name says nothing, such as `core` or `v2`). Images named in the text count only when GitHub says the repository is no fork, so without `gh` and under the exam cache only the repository's own name is asked. A fork's own image in its owner's namespace is the fork's and is shown |
| `confirmed_by: null` with `stated_in: "readme"` or `"compose"` | the repository's README or compose file names the image, the registry has it, and it passes the name rule: the repository name is whole words of the image's name, and an image outside the owner's namespace needs more than a shared word (the owner is named after the project, as go-gitea for `gitea/gitea`, or the namespace is the owner's apart from separators, or it is `<repository name>/<common word>` as `vaultwarden/server`). Weaker than a confirmed package: nothing on the registry's side points back. A fork gets none from its text |

`stated_in` is also set on an owner-confirmed image that the text names; a missing key means "not stated". A Docker Hub
image not updated for three years is not shown. At most 4 images named in the text are checked per candidate; among the
images that exist, one named exactly like the repository makes those that only hold its name among other words side
images, which are not shown. The budget is 3 s and 40 registry requests per step; a judged search has two steps (the
judge's leading candidate, then the first ten). What was not checked is a line in `unavailable` (`images/time`,
`images/budget`, `images/compose`, `images/<registry>`).

## Judge

| Field | Meaning |
|---|---|
| `verdict` | `use`, `verify`, `partial`, `no-strong-candidate`, `inconclusive`, or null if the judge was asked but could not answer (the result is then incomplete) |
| `reason` | why there is no verdict (a text; then only `verdict` and `reason` are there), or why it is inconclusive (a list, empty otherwise) |
| `incomplete` | why the coverage is broken (sources that failed, candidates not judged, unreadable READMEs) |
| `counts`, `labels` | label per candidate, see below |
| `coverage` | how many candidates and conditions were judged: `sources`, `candidate`, `pool`, `judged`, `conditions`, `unproven` (with up to 5 `unproven_names`), `not_judged` |
| `details` | the first judged candidate (`candidate`): `proven`, `unknown`, `violated`, `verify` (what you should check, also a violation that the judge reported without proof; also when hardly anybody uses or maintains a tool that fits), `exclusions_unknown`, `full_readme`, `risks`, `fit_but_neglected` (tools that fit but that nobody seems to use or maintain, when a well-used one leads). An exclusion starts with `not: ` in all of these lists |
| `notes` | second look, judge family |
| `adapter`, `over_budget` | which model judged; number of GitHub searches skipped by the budget |
| `fit_with_open_exclusion` | how many of the tools that count as `fit` say nothing about an exclusion of the need: they may break it |
| `fit_unfinished` | how many of them call themselves alpha, beta, experimental or not ready for production |
| `fit_with_open_assumption` | how many of them lack proof of a requirement that the model read into the need (`assumptions`) |
| `all_proven` | up to 3 tools with every condition proven that the need states, the exclusions too (not what the model only assumed) |
| `ruled_out` | up to 10 tools that break a condition the need states, with that condition: a known tool that is missing in `candidates` may stand here |

## Defaults

| Field | Meaning |
|---|---|
| `files` | list of `{scope, path}`: the files read; `scope` is `user`, `project` or `variable` (named by `BUILTALREADY_CONFIG`) |
| `keys` | key → scope of the file it came from, for the keys in effect (a key that an environment variable or the call replaced is missing) |
| `conditions` | list of `{kind, text}`: the conditions the files add (`must`, `must_not`; license rules as "licensed under MIT or Apache"); after a deep search they are in `spec` too |
| `judged` | whether a judge gave a verdict in this search, so that the conditions were checked; `false` in a quick search and when the judge could not answer |

## Nested objects

The fields of the objects inside the result (the schema has their types).

| Object | Fields |
|---|---|
| `unverified` | `name`, `url` |
| `registry_matches` | `status`, `name`, `url`, `note`, `scope` |
| `models` | `suggestion`, `relevance`, `web`, `judge`, `failed`; missing when only the suggestion and the relevance check ran and nothing failed |
| `searches` | `summary`; with `--all` also `used`, `skipped` |
| `spec` | `job`, `form`, `language`, `platform` (each `{value, origin}`), `must`, `must_not` (lists of `{text, origin}`), `anchors`, `queries`, `names` |
| `assumptions` | `field`, `text` |
| `web` | `family`, `note`, `incomplete`; with `--all` also `candidates` (`{name, urls, reason, flag}`) |
| `evidence` | `condition`, `kind`, `state`, `quote`, `source` |
| `packages` | `manager`, `name`, `confirmed_by`, `signed`, `first_published`, `much_used` (unsigned packages: its own counts, not those of another package of the project), `one_sided` (the repository names it, its registry page does not point back), `one_of_several` (maybe one part of the project), `outdated` |
| `images` | `name`, `tag`, `confirmed_by`, `stated_in` |
| `coverage` | `sources`, `candidate`, `pool`, `judged`, `conditions`, `unproven`, `unproven_names`, `not_judged` |
| `details` | `candidate`, `proven`, `unknown`, `violated`, `verify`, `exclusions_unknown`, `full_readme`, `risks`, `fit_but_neglected` |
| `files` | `scope`, `path` |
| `conditions` | `kind`, `text` |

## Adding a field to the output

The tests fail until each of these steps is done:

1. the code puts it into the result or the candidate, and its name into `RESULT_FIELDS` or `FIELDS` of `core/view/json_view.py`
   (a nested object's field needs no constant);
2. `data/schemas/output.json`: the property with its type, how an unknown value shows (`?`, missing, `""` or null), and
   `required` only if the short form can never leave it out (an empty value is left out there);
3. `core/output_types.py`: the same field with the same kind of value in the TypedDict (`NotRequired` unless required);
4. this page: a row in its table (Result, Candidate, Judge, Defaults or Nested objects);
5. a line in the changelog. `schema_version` stays: a new field is compatible.

A `required` field also goes into the sample outputs in `tests/data/output`.

**A fact from GitHub** (forks, say) needs four more places. Without the first two the field exists and stays `?`:

1. `sources/github/github_batch.py`: the field in the query (`FIELDS`) and in `rest_shape`. Stored records of the earlier query
   are then read again by themselves;
2. `core/candidate_rows.py`: `candidate_from_repo` and `empty_candidate`. `enrich.refresh` renews every field of
   `candidate_from_repo` that `enrich.NOT_RENEWED` does not name;
3. `core/candidate.py`: the field in `Candidate`. Without it the type check fails with a long message about a dictionary;
4. `test_every_fact_of_the_query_reaches_the_candidate` in `tests/sources/github/test_github_batch.py`: add the fact. The fake
   GitHub answers only the fields that the query names, so this test shows a gap.

**A column of the table**: `METRIC_COLUMNS` in `core/view/render.py`. If the terminal list shows it too, also `LISTED` in
`core/view/terminal.py`; the hint below the list names the others.

## Errors

A call that ends with exit code 2 prints one object without a result. The message stands on standard error too:

```json
{"schema_version": 2, "error": {"code": "usage", "message": "say what you need, for example: builtalready \"csv diff viewer\""}}
```

| `error.code` | Meaning |
|---|---|
| `usage` | the call or a file that it names is wrong; correct it |
| `failed` | something outside the call: the disk, a permission, a missing file or the network |

The other commands with `--json` print the same object. In the schema it is `#/$defs/error`, apart from the result: look for `error` first.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | complete |
| 1 | no source could be scanned |
| 2 | wrong usage |
| 3 | incomplete result; not the same as "no such tool" |
| 130, 143 | interrupted (Ctrl-C, SIGTERM); standard output then contains one line starting with `builtalready: INTERRUPTED` |
