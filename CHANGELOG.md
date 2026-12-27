# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
versions follow [Semantic Versioning](https://semver.org/). Before 1.0, minor versions may break things.

## [Unreleased]

## [0.46.0] - 2026-12-27

In short: `check` asks the registry that you name and never shows the command of another package than the one you asked for.

### Security
- `check npm:react-dom` read hot-loader/react-dom and showed its command. A named registry or its address is now asked and nothing else; the JSON says in `hints` which repository a name was read as, and which project has the package of that name.
- A Go module of a project that hardly anybody uses gets no command.
- SECURITY.md says that the CLIs of the models add the working folder, the system and the shell to a question.

### Added
- `check npm:react-dom` finds the package by its signed origin, although no text of react names it.
- A first pick that hardly anybody uses names the far better known tools that do a part of the job (PDF2Excel beside tabula and camelot).
- Words of the need that the first pick never says, but most of the others do, stand in "check first".
- The table marks a fork.

### Changed
- "You name X" is now "The need has the name of X in it".
- An open exclusion of a deep search says whether the package installs the thing.

### Fixed
- "Install Detectron2 separately, it is not distributed via PyPI" is no warning about the package of deepdoctection.
- The hook that `init` writes no longer speaks of a plugin.

## [0.45.0] - 2026-12-27

In short: `check` answers about the package you typed, the first pick is no longer an obscure tool beside a standard one, and proofs that the judge gave are no longer refused for the words "not exactly the same".

### Security
- An unsigned package gets a command only with downloads and dependents, as SECURITY.md says; 0.44.0 let a million downloads alone suffice. A test compares the page with the code.
- An excluded well-known tool in small letters ("without clap") leaves the search words, also without a model.
- Blunt warnings about a copy are recognized ("contains malware", "steals credentials", "lookalike", "knock-off").
- SECURITY.md names pypi.org and says that one search often asks both OpenAI and Anthropic.

### Changed
- `check vite-imagetools` shows that package first, with its use and its command; if the project does not confirm it or has left it, it says so.
- A tool that hardly anybody uses is not the first pick if another one whose texts name the whole need is used far more.
- An example with PostgreSQL does not count against a tool whose README names SQLite as the default (healthchecks).
- "Its text says nothing about" is now "not settled by its text": the text may name an alternative.
- A package without a known repository and without use stands with the little-used tools.
- For a need on Android or iOS no `pip install` of another tool is offered.

### Fixed
- "Finds images which are not exactly the same" was read as a denial; czkawka stood 14th of a deep search and is first now.
- PyPI is asked for the source of a package if deps.dev knows only a sponsors page (asyncio-redis-rate-limit).
- `vosk` of vosk-api is shown, with the note that it is old, instead of "no package was found".
- "No license detected" and "unclear license" stay out of the risks if the package record settled it, and what a single option needs is no need of the tool (imgdupes and a GPU).
- `status` shows no path for a history that is switched off.

## [0.44.0] - 2026-12-27

In short: `use` no longer rests on the README of a version that is not released, more given-up projects are recognized, and the use of a renamed package is counted right.

### Security
- `BUILTALREADY_NO_MODEL=1` stops `check` from reading pages of other sites for the conditions, as `--no-model` did and SECURITY.md said.
- A signed package whose use is unknown gets the caution "hardly anybody uses it" too.
- The program that builds the release files is pinned by version and checksum.
- `check "acme:x/tool"` ends with an error instead of showing another project called `tool`.

### Added
- `judge.ruled_out`: the tools that break a condition, with the condition.

### Changed
- A README that describes a pre-release ("The v4.0 series is provided as a pre-release") allows at most `verify`: `pip install APScheduler` brings 3.11, the proof came from 4.0.
- From the fourth row on, a package with a million downloads a month stands before hardly used ones.
- A name that only the project's manifest uses is no longer worded as the project's own package (segment_anything).
- The README says how the list is ordered, and that the first install command is not covered by the signature.

### Fixed
- Downloads of react-day-picker: 7 million of its new name were shown instead of 230 million.
- Notices of the end behind many badges, or worded "announced the deprecation of" or "Maintenance mode." (realm-kotlin, html5-qrcode).
- RapidFuzz, 3.8 million downloads a month, was called "little used" because nobody had counted its dependents.
- A tool found through crates.io had no language, so the warning about another language was missing.
- `status` calls the reserve model by the name that the README uses.

## [0.43.0] - 2026-12-27

In short: `private` words cannot be turned off by accident, a license file with terms of its own is no longer called Apache or MIT, and a deprecated tool does not start the list.

### Security
- The `private` words of your user file count always, also with `BUILTALREADY_CONFIG=/dev/null` or another file.
- The last check before sending reads the prompt of the reserve model (Antigravity) too.
- More warnings about copied packages are recognized ("has no link with", "an outdated reupload", "owned by a different person", "not from the authors").

### Changed
- If the license file has terms of its own, `license` stays `NOASSERTION` and a license condition stays open, whatever the package record says (fastapi-limiter had `use` for "MIT, BSD or Apache").
- "Start here" passes over a tool whose package was deprecated if another solid one does the job (odiff instead of perceptualdiff), and says so.
- A package that the project names, but whose registry page does not point back, says exactly that instead of "NOT confirmed" (filepond). New field `one_sided` in `packages`.
- README: `check` stands before the details of the list.

### Fixed
- `go get` with the path of the repository although its `go.mod` has another one (modernc.org/sqlite).
- "Its description names what you exclude: cgo" beside a tool that calls itself cgo-free.
- An exclusion in a German, French, Spanish, Italian, Portuguese or Turkish need is named in the output ("Java gerektirmesin").
- "Tolerant to X" and "even if X" are conditions that a quick search says it did not check.
- An empty group heading in the terminal.
- `brew install kubernetes-cli` for kubernetes says that it is maybe only a part.

## [0.42.0] - 2026-12-27

In short: a `private` word is checked again right before anything leaves the machine, and `use` now means that your exclusions are proven too.

### Security
- Every address, every request of `gh` and every prompt is checked for `private` words right before it is sent, whatever step wrote it. 0.40.0 and 0.41.0 still sent one that stood in a stored query of `--in-house`, or whose letters were written in another Unicode form.
- More warnings about copied packages are recognized ("we never registered it", "belongs to a different team").
- A signed package that hardly anybody uses gets a caution beside its command.

### Changed
- **`use` only if every exclusion is proven too.** If no text says anything about "without X", the verdict is `verify` and names it. Before, the verdict was `use` with a note.
- `start_here`: the package of the language that you ask for comes first (mpatch: `pip install`, not `cargo add`); fully proven tools stand first in `otherwise`; it says why the first tool of the list is not the one to start with.
- If only archived tools do the whole job, the output says so.
- SECURITY.md: how to install the checked file has its own section, and the problems of earlier versions stand at the end.

### Added
- `builtalready check` takes a package name or an address too (`check vite-imagetools`, an npm or PyPI page).
- A README section "Installing from source" counts as a way without Docker (umami), and the package that the README calls the preferred one gets the command (react-day-picker).

### Fixed
- Packages whose links deps.dev lacks are confirmed with PyPI's own record (microsandbox).
- An upload of model weights was shown as the last release (homr).
- "written in None" beside a package of unknown language.
- Few downloads beside many stars name the package that was counted (czkawka).
- The reminder of the plugin for subagents stays silent if the command is not installed.

## [0.41.0] - 2026-12-27

In short: `private` words are found wherever they stand, documentation in `.rst` is read, and "you can build it with this" no longer counts as "it does this".

### Security
- A `private` word in a condition of your own configuration file, or written with letters outside ASCII in `--spec-json`, stops the search too. 0.40.0 sent such a search.
- The Windows commands name the exact package and the list that was read: `winget install --id X -e --source winget`, `scoop install main/X`.

### Added
- `builtalready check zod`: a well-known name alone is enough if only one repository has it; the output says which one was read.
- The names that a model suggests are looked up on PyPI also if the need names no language (drafthorse).
- An open exclusion such as "requires MongoDB" says which databases the text names instead.
- Descriptions for the fields of `judge` and `details` in the JSON schema.

### Changed
- Deep search and `check`: a condition for which the text only shows what your own code can do stays open and says so (stamina and the `Retry-After` header).
- In a terminal: web candidates that already stand in the list are left out, and the numbers at the end are shorter; `--table` has all of them.
- The session reminder of the plugin says how to install the command if it is missing.

### Fixed
- The documentation search read only `.md` files; now `.rst`, `.mdx` and `.adoc` too (urllib3).
- "Its authors deprecated the package" stood beside a package of which only the older release is deprecated (node-zugferd); now the release that they name is shown.
- "Unsigned and little used" was said of packages that are signed or much used.

## [0.40.0] - 2026-12-27

In short: a Windows command only with proof, words that never leave your computer, and exclusions that are read from the README.

### Security
- 0.39.0 showed the `winget`, `scoop` or `choco` command of a README without proof. Now the record in the winget or Scoop list must download from the project's own releases; else no command is shown. Chocolatey commands are no longer shown.
- New key `private` in your configuration file: a search or `check` whose text contains one of these words is refused before anything is sent, also to a model.
- "We already have X and do not want it" and "X is out of the question" are read as exclusions.

### Added
- A warning if the license file of the repository has terms of its own beside the license of the package (fastapi-limiter), and a note if a project under the GPL is dual-licensed (RocksDB).
- The licenses of the alternatives stand in "if it does not fit".

### Changed
- An excluded thing: the README is read for all 15 rows of the table, "**Requires**: Java 11+" and "Use … Docker Engine" count as needed, "Installing as binary" as a way without Docker. If the README does not say it, the warning says so instead of "it may be optional".
- The first pick: a tool whose texts lack words of the need stands behind a known one that names them (react-day-picker before react-spectrum for a date range picker).
- "Not checked, for example: …" where the conditions are read from the wording of the need; "zero dependencies" is one, "the next run in a time zone" is none.

### Fixed
- "Has runtime dependencies" stayed open for npm packages on the day of a release (axios, cron-parser); the names of the dependencies are shown as the proof.
- The license of a scoped main package counts in a search too, not only in `check` (ariakit).
- The downloads of somebody's copy are not shown for a project (react-phone-number-input).

## [0.39.0] - 2026-12-27

In short: a name that you exclude is in no search on any path, a command for Windows, and "without Docker" is answered.

### Security
- A name that the need excludes was still searched for with `--no-model` and a condition option (`--must`, `--job` …). All searches pass one check now, and a test looks at every address that leaves the computer, for 28 combinations of needs and options.
- More warnings about copied packages are recognized ("the name was already taken", "refers to a different library", "not affiliated with the package").

### Added
- On Windows: the README's own `winget`, `scoop` or `choco` command for tools that are on Homebrew (lychee, ripgrep, bat).
- `check` and the first pick say if the project calls itself alpha, beta or experimental; "Status: pre-1.0 alpha" is recognized too.
- A project that moved away from GitHub (SheetJS) gets no install command: the new address is named.

### Changed
- "Without Docker": a README heading such as "Non-Docker" or "Run without Docker" proves it, a tool that is run only in a container moves back, and an image is no reason to take a tool (Uptime Kuma was 11th, now 1st).
- A tool that is less than 180 days old is not the first pick beside one with ten times its stars.
- In a terminal: two packages per candidate, and one line always says whether a model took part.
- MCP: hints name the arguments of the tool, not options of the command line.
- A need that names only what you do not want is refused with an explanation.

### Fixed
- "unclear license" no longer stands beside a license that the file names (minimap2).
- "0 dependents" of one registry is not shown as the use of a project that publishes in several.
- A binding (`mappy`) is not offered as the install command of the program (minimap2) on Windows.
- "runs without X" and "requires X" as an exclusion count once; a doubt of the judge stands once.


## [0.38.0] - 2026-12-27

In short: a stricter "use", no command for a brand-new signed package, and no condition of the need gets lost.

### Security
- A signed package that is less than 90 days old gets a warning and no install command, unless its project is established (older than 90 days with 100 stars, or 20,000 downloads a month).
- "rather than X", "minus X", "don't suggest X", "not from X" and a plain "not x" at the end are read as exclusions too.
- More warnings about copied packages are recognized ("is not this project", "an unrelated package", "this package was hijacked").

### Added
- A condition on the runtime ("needs Python 3.10 or newer", "works with Node 18") is settled by `requires-python`, `engines` or `rust-version` of the project, with `its manifest` as the source.
- A warning if the README asks for a commercial license (unioffice), and for models under CC BY-NC (BirdNET).
- If the first pick has no install command here, the next one that has a command is named (lychee on Windows).

### Changed
- `use` is stricter: not for a tool that does only a part of the job by its description, and places in lists do not carry a tool with a few stars before the standard one (griffe).
- ", not a cloud service" is listed as not checked, also beside another condition.
- The fork or successor of an excluded tool is no longer pushed back (hello-pangea/dnd for react-beautiful-dnd).
- In a terminal: "in 3 curated lists", "package: …", and less that nobody can act on. An open exclusion reads "open, its text does not say".

### Fixed
- The note about another language stands on tools that do a part of the job too.

## [0.37.0] - 2026-12-27

In short: a name you exclude stays out of the searches in many more wordings, with a model too.

### Security
- A name that the need excludes is no search word in 15 tested wordings ("not X" without a comma, "other than X", "unlike X", "without our internal X"), with and without a model. SECURITY.md says what is still not recognized and what to use for a secret name.
- The doubt about an unsigned package stays in `start_here.check` when the project also has a container image.
- The terminal list says "unsigned and little used" where it said only "confirmed".
- More warnings about copied packages are recognized ("unauthorized", "phishing", "held by another person").

### Added
- A warning if the README forbids commercial use of the tool or of a part of it (snaphu-py).
- The schema describes the error object of a failed call (`#/$defs/error`).
- `check` reads the compose files in a folder that the README links to, and counts Valkey as Redis (paperless-ngx).

### Changed
- "in Rust or C++" is no filter for one of the languages any more.
- `judge.details.verify` always names the open exclusions too, not only with the verdict `use`.
- In a terminal: an empty line between the groups, "downloads/month", and "ok, not the case" for an exclusion that a tool keeps.
- The install part of the README is a list.
- For a Go module: a program is installed as its README says.

### Fixed
- "needs a dependency at runtime" is settled by the package registry.
- The WTFPL is recognized in a license file that GitHub calls unclear.
- A side clause of the need does not name the thing that is searched for.

## [0.36.0] - 2026-12-27

In short: a "proven" needs every word of the job, and an excluded name no longer leaves the machine in a search.

### Security
- With `--no-model`, a name that the need excludes ("not Acme-internal") is no search word any more. A plain word ("without downtime") stays one, and the line "Read as excluded" says so.
- More wordings of a warning about a copied package are recognized, also in German, French, Spanish and Turkish.
- A quotation mark in a description cannot end the quotation in `check`.

### Added
- A license in the need (", MIT license") is compared with the license of each tool: one that contradicts gets a warning and is no first pick.
- `judge.fit_unfinished`: how many of the proven tools call themselves alpha, beta or experimental.
- `--must-not archived` is settled by GitHub's flag.
- ", no Java" and "ohne PHP" are read as exclusions.

### Changed
- If the judge itself misses a word of the job ("pandas not mentioned"), the job is not proven, and a tool that names all of it comes first.
- The commands in SECURITY.md stand on one line each, so they also work in PowerShell 7.
- In a terminal: short numbers in `check` too, "no description" instead of "?", and clearer words for a project in maintenance mode.

### Fixed
- "This library is **no longer maintained**" was missed because of the bold type (react-sortable-hoc).
- `pip install mappy` for minimap2 now says that it may be only a part, and the use says "of mappy".
- A stranger's package took away the release date of GitHub (rustfs).
- A much used package whose age is unknown was called "new or little used".
- Development tags of an image (`dev`, `nightly`) are not shown.
- Markdown escapes in the hints of the JSON output.

## [0.35.0] - 2026-12-27

In short: exclusions of the call work in a quick search, and the first pick carries every warning that is known.

### Security
- A package that became a product of its own is not confirmed for the repository it was once released from (`ultralytics` for yolov5).
- A package that its authors deprecated on npm (`request`) gets a warning and no install command.
- Free text in the license field of a package is not shown as a license.

### Added
- A Python tool that a model names by its package is found through PyPI (`patch-ng` is conan-io/python-patch-ng).
- A first pick without a count of downloads is compared by stars, and one whose changes all lie within its first weeks says so.

### Changed
- `start_here.check` has what the judge warns of (`verify` and `risks`).
- Where Homebrew does not run and no other command is safe, the other packages are named with the reason.
- The conditions of the call are named when nobody checked them.
- In a terminal: no "0 dependents" beside downloads, a heading before the short rows, no second line about `--no-model`.
- The skill says that a deep search on Windows needs Codex for the web part.

### Fixed
- `--must-not "Uptime Kuma"` was ignored in a quick search, because the name has two words.
- "Needs Redis" is no risk if the README proves that Redis is optional.
- The use of a package that the project left behind is marked (uptime-kuma on npm).
- A name of the model that a candidate gives itself ("Fathom Lite") is not listed as missing.

## [0.34.0] - 2026-12-27

In short: `check` says whose fork a repository is and settles more conditions from facts, and exclusions read clearly.

### Security
- `check` says first that a repository is a fork, and that GitHub has it under a new name; `fork_of` in the JSON.
- An example package beside other parts of a project is no install command (`pip install mcp-server-git` for all MCP servers).
- Two more wordings of a warning about a stranger's package are understood.

### Added
- "Must not require X" looks at what the project's own package installs (`check` only): a needed package breaks it, a mere client is
  doubtful, and an absent one is said beside the open condition.
- "Written in Go" is met or doubtful by GitHub's language.
- A first pick whose package is a young 0.x successor says so (`@dnd-kit/react` after `@dnd-kit/core`).

### Changed
- An exclusion that holds reads "ruled out: ...", not "met: ... (you do not want this)", which looked like the opposite.
- `Verdict: USE` names what you excluded and nobody could prove.
- "If it does not fit" names only tools that are known or used.
- Without a first pick the reason is given: the best one has no license and hardly anybody uses the others.
- A tool without a package says so instead of showing nothing; the terminal says "confirmed", `--table` how.
- "Backed by X" is a condition.

### Fixed
- The release date of a side package is not shown as the project's (openstatus: 2023, from a widget).
- The use of one of several packages names that package.

## [0.33.0] - 2026-12-27

In short: conditions that a README lists are proven, and use and license of the first pick are right in more cases.

### Security
- The verified installation in SECURITY.md stops at the first command that fails; before, a pasted block went on to install.
- More warnings about a hijacked package are understood ("has been hijacked", "we lost access to the PyPI package").
- A formula with a name of its own (`mmctl` for Mattermost) says that it may be only a part of the project.

### Changed
- On Windows no `brew install` is shown: another package of the project, or a hint to its own instructions.
- In a terminal the first pick stands once more at the end, and large numbers are short everywhere.
- Lookups that fail for many candidates take one line per source.
- A small repository with the name of a much larger one (a copy?) goes after the others.
- Open conditions read "its text says nothing about: ..." and the judge's reason is cut after a whole word.

### Fixed
- The items of a list in a README were read as one sentence, so "Add missing brackets" denied "Repair truncated JSON" below it.
- Go modules show the use of their most used major version, not of the newest one (cenkalti/backoff: 67,625, not 324).
- Meilisearch was called "not an open-source license"; only a part of it is under the BUSL.
- "X is now replaced by Y" at the top of a README counts as given up.
- The note about unconfirmed packages names them, and appears only if one is shown.

## [0.32.0] - 2026-12-27

In short: a deep search finds what a README states further down, and the list in a terminal is shorter.

### Security
- A crate with `publish = false` and a Python project with the classifier `Private :: Do Not Upload` no longer confirm a package
  of the same name: it is somebody else's.
- More warnings about a stranger's package are understood ("Someone else holds the name on PyPI", "We don't have a PyPI package").

### Added
- A deep search names the tools that it eliminated, with the reason.
- The end of the output says which model read the need, and how to avoid it.

### Changed
- In a terminal the candidates from the sixth on take two or three lines, and large numbers are short (3.6M/month). `--all`, `--table`
  and `--json` show everything.
- A tool without a license is no longer the first pick; the output says so if nothing else does the whole job.

### Fixed
- The first look of a deep search read only the start of a README and called a condition "not proven" that stands further down
  (OpenFeature in Bucketeer).
- `check --must` with a license ("is itself AGPL") is decided by the license.
- The package for the framework that the need names is found in folders with a scope too (`@uppy/react`).
- A side package or an old GitHub release no longer makes a project look years old (FilePond).
- A crate without a repository counts as written in Rust when another language is asked for.
- `check` says "only maintained" or "given up" instead of "active" (Moment.js), and shows descriptions without Markdown escapes.

## [0.31.0] - 2026-12-27

In short: exclusions are read as whole names, and the first pick is compared with every other tool that does the job.

### Security
- `check` with conditions no longer puts the repository's description into the instructions of the judge; it stays inside the fence.
- A formula or cask that is only a part of a project gets no install command (`dartaotruntime` for the Dart SDK, one Nerd Font).

### Added
- `--must "works without Redis"` is read as the exclusion "requires Redis", and a memory backend in the README proves it.
- `builtalready chekc owner/name` asks whether you mean `check`.

### Changed
- "Far less used than" looks at all tools that do the job, not only at the next one, and says how much the other is used.
- The use of one package of several names it: "(of @dnd-kit/react)".
- The numbers behind a verdict (coverage, budget) stand at the end of the output.
- The warning about a new unsigned package names its registry.

### Fixed
- "not uptime kuma" was ignored, and "without uptime kuma" excluded the word "uptime".
- DOMPurify and RxJS had a false warning about copies and no install command: a script and an unpublished beta version were read
  as warnings. 107 of the most used npm and PyPI packages were tried.
- FilePond and openstatus showed the use or the age of a side package as their own.
- A need in another language got "neither its description nor its README names" with its foreign words.
- A listed tool was also named as missing if the model wrote its owner and name as words.

## [0.30.0] - 2026-12-27

In short: the use that is shown is that of the package you install, and "Start here" quotes the README line that names the thing.

### Security
- Every sentence that holds an install command passes the same check as the command itself. 0.29.0 printed `cargo add` for an unsigned
  crate next to a Homebrew command without it.
- SECURITY.md says what `check` with conditions sends: names in them go to GitHub's code search, and linked documentation is read.

### Added
- "Start here" quotes the README line that names what you need, or says which words neither description nor README has.
- `check` begins with one line: is it alive, is it well known, are there warnings?
- Warnings `in maintenance mode by its README` (moment) and `no GitHub repository known`; a package without a repository gets the
  license and the last release of its registry.
- `continued at` also for a package that went on in another repository of the same owner (primevue).
- `Read as excluded: ...` says which names were taken as exclusions.

### Changed
- Downloads and dependents are those of the package in the install command (jiter: the one on PyPI, not the crate). If its registry
  has none, the line says whose count it is.
- `check` answers `verify`, not `use`, while something you exclude is open.
- The other tools under "Start here" begin with those that meet every condition.
- MCP results come without indentation, a fifth shorter, and MCP errors name MCP tools.
- `setup --dry-run` also lists the files that are already there. The list of a search ends with fewer lines.

### Fixed
- "Java gerektirmesin" (Turkish: must not need Java) was read as a wish for Java.
- A Go module was called "little used" beside 67,453 dependents.

## [0.29.0] - 2026-12-27

In short: only a project's own package speaks for it, and "Start here" is stricter about what it puts first.

### Security
- The dates, downloads and dependents of an unconfirmed package are no longer shown as the project's (openai/CLIP had those of a
  clipboard manager of 2013), and a package that is more than a year older than the repository is not named at all.
- An unsigned package gets an install command only with downloads and dependents together and a known age. SECURITY.md has the numbers.
- More plain warnings against a copy are recognized ("do not trust the npm version", "is a different tool", "a fork by someone else").
- SECURITY.md binds the check of a release file to its version and workflow.

### Added
- If a package was left behind, the project's package for the framework in the need takes its place (`@dnd-kit/react` for
  `@dnd-kit/core`), with its use. `check` lists the packages for React, Vue, Svelte, Angular and Solid (TanStack/query).
- `continued at groodt/retrying`: a repository without updates whose package went on elsewhere.
- `check` answers "no dependencies" from the registry, and its JSON has `start_here` without conditions too.
- "Start here" says when the first tool is far less used than the better known next one, and names the tools with every condition proven.

### Changed
- "Start here" prefers a tool with a license and some use, if one does the job.
- The line about unchecked conditions repeats them: `Not checked: "with progress bar"`.
- "Its text does not say" is now "not found in the text that was read". The package has a line of its own in the list.
- Next to a Homebrew command stands where it runs, and the Go module or crate for your code.

### Fixed
- "Zero external dependencies" proves "no dependencies".
- "Without" in short Spanish needs and as a Turkish ending (`bulutsuz`) counts as a condition.
- The full text of the AGPL is recognized as a license file.

## [0.28.0] - 2026-12-27

In short: the package fits the framework in your need, and an install command rests on the use of that very package.

### Security
- An unsigned package gets an install command only if its own downloads or dependents show the use (`much_used` in the JSON). Until
  now the numbers of another package of the same repository could speak for it (the crate `safetensors` for the one on PyPI).
- A tool that breaks one of your conditions, or whose conditions the judge doubts, gets no install command.
- More warnings against a copy are recognized ("was grabbed by a third party", "no control over", "PyPI's widget is a different tool").
- SECURITY.md shows the installation with the hash of every dependency; the skill names a fixed version of guarddog.

### Added
- "Carousel for React" leads to `embla-carousel-react`, not to its core, and "fetching for Vue" to `@tanstack/vue-query`: the package
  for the framework in the need goes first, if the project and the registry name each other.
- A warning if the README names a license of the model weights: the license in the row is that of the code.
- "Start here" names a server's own container image.
- `check_tool` over MCP reports progress and ends when the client cancels.

### Fixed
- "Works on Python 3.10" is broken by "3.10 is no longer supported", as "supports Python 3.10" was.
- "Runs with SQLite, without a database server" is checked as two conditions; as one it stayed open for every tool.
- "With time zones", "MIT-licensed", "works on Windows" and "for Python 3.10" count as conditions that a quick search did not check.
- A tool with several backends is not pushed back because one of them is excluded (RxDB for "not Firebase").
- `check` shows the packages and the use of repositories where only a search did (mui/mui-x).
- A package of a language's registry goes before the Homebrew formula of the same name (`typescript`), and a side formula
  (`libtensorflow`) is no install command for the project.
- npm names without a known repository are no alternatives in "Start here".

## [0.27.0] - 2026-12-27

In short: an install command is only shown when it is safe to copy, and `check` works over MCP too.

### Security
- "Start here" and `check` print an install command only for a signed package, one that Homebrew checked, or an unsigned one that is
  not new and that many use. For any other one they say why there is none.
- A package whose signed origin is a repository of somebody else is not confirmed.
- More warnings against a copy are recognized ("isn't ours", "did not come from us", "is a trojan"); a credit for another project
  ("adapted from … (not on npm)") is no longer taken for one.
- The program that looks for known vulnerabilities runs in a job of its own, away from the files that are signed.

### Added
- The MCP server has `check_tool`: one repository, with conditions.
- `builtalready check` takes `--no-model`, and a wrong name gets a suggestion.

### Fixed
- The command is never the one of another registry (a Python client for a service in Go). For crates and Go modules the text names
  the commands.
- A repository with several packages of one family (`imagetools-core`, `vite-imagetools`) gets no single command.
- The downloads of another package are no reason in "Start here", and a tool with a warning is no alternative there.
- "With time zone support" and conditions in German, French, Spanish, Italian, Portuguese and Turkish are named as not checked.
- "A service with a Go SDK" no longer marks services in other languages.
- Packagist packages without a release no longer show the day of the last look as their release.
- In a deep search a tool with a handful of stars and no use stands behind a well-used one with one open condition.

## [0.26.0] - 2026-12-27

In short: the answer starts with one tool, its install command and what to check first, and `builtalready check owner/name` looks at a
tool that you already have in mind.

### Added
- "Start here": the first tool to look at, the command that installs it (only for a package that is proven to be its own), why, and
  what to check before. In the list, in the table and in the JSON (`start_here`).
- `builtalready check owner/name`: the facts about one tool in seconds; with `--must` and `--must-not` a model looks for the proof of
  each condition in the tool's own text and the answer quotes it.
- If the need names a well-known tool ("a sitemap for my Next.js site"), the answer says to look first whether it does this itself.
- A release has `requirements-all.txt` too: the hashed versions with all extras. `requirements.txt` holds only what the command needs.

### Security
- The age of a package is read for Packagist, Hex and pub.dev too, and the label says "unsigned" where a signature could be and is not.
- More warnings against a copy are recognized in a README.
- Your switches against telemetry (`DO_NOT_TRACK`, `DISABLE_TELEMETRY` and two more) reach the model programs.
- A release is not published if a dependency has a known vulnerability; the one exception (Pillow, extra `embeddings`) is explained in
  SECURITY.md.

### Changed
- A quick search reads the READMEs of the first tools for what you exclude: one that asks for Docker under "Prerequisites" stands
  behind the others, one that calls it optional gets no warning.
- In a terminal the credits of the data sources take one line; `--table` has them in full.

### Fixed
- A quick search understands "must not need Docker", "doesn't require Redis" and ", not Matomo" as exclusions, not only "without".
- "Works on Windows without WSL" needs a proof for both parts, and "No Docker or WSL required" in a README about Windows is one.
- A package with the repository's own name, years of age and more than 100,000 downloads a month is no longer "not confirmed" (Swiper).
- A name that is only reserved in a registry (version 0.0.0) is not shown as a package.

## [0.25.0] - 2026-12-27

In short: every package says whether it is signed and how old it is, "must not require X" can be proven by a built-in alternative, and
an old tool that is the only one for the job is no longer hidden.

### Security
- Every package says whether its origin is `signed` and when it was `first_published`. An unsigned package less than 90 days old gets
  a warning, and if the repository was already more than 180 days old when it appeared, it is not confirmed: that is what a copy
  under a free name looks like, whatever the README says.
- The JSON says in `notice` that texts from repositories are data, never instructions.
- A release has `requirements.txt`: the versions of all dependencies with hashes, signed like the wheel.
- More warnings against a copy are recognized ("not created by us", "do not install widget from PyPI").

### Changed
- "Must not require Redis" asks whether Redis is needed, not whether it is named: a deep search accepts a quote for a built-in or
  default alternative ("comes with a built-in memory store") or for "Redis is optional", and a quick search no longer moves a tool
  back that names other stores too (rate-limiter-flexible).
- The MCP tool's own description says when to use it and how to read the answer.

### Fixed
- An old tool that does the job stands before those that do not. FreeDots, the most exact answer to "MusicXML to braille music",
  fell behind four wrong tools and out of the short list, without a word. The relevance check is now also
  asked about old tools that their age had moved out of its reach.
- The compose file of a library no longer speaks against it ("requires Redis"): it starts what the tests of the library need.
- `critical` (npm) and `html-proofer` (RubyGems) were "NOT confirmed": a registry entry that names the repository as `owner/name`, or
  only as the homepage, counts as pointing back.
- A README that ends its support ("I decided to finish supporting HummusJS") counts as given up.
- `last release 8 years ago` is noted when the repository is still worked on but what you install is that old.
- A tool that the model named by its description is no longer listed as missing; an empty condition gets a clear message.

## [0.24.0] - 2026-12-27

In short: what you exclude counts in the order, a deep search starts with the tool to take and what to check, and a README that
warns against a copy blocks every unsigned proof.

### Security
- If the README warns against a copy of its package or says that the project is not in a registry, only a signed origin confirms a
  package there. Its own manifest no longer does, more wordings are recognized, and the row carries a warning.
- Text that GitHub does not show (`[//]: # (…)`, link definitions) proves no condition.
- `constraints.txt` names the dependencies of all extras.

### Changed
- A quick search puts a tool whose topics or description name what you exclude ("must not require Redis") behind the others that do
  the job, and the JSON says in `hints` that nobody checked the conditions.
- The verdict of a deep search starts with the tool to take and what to check about it. Tools with every stated condition proven are
  named even if something that the model only assumed is open.
- The table shows "does the job" as its second column; unknown numbers are left out of the usage; a line explains "NOT confirmed".
- A deep search also looks at the compose example in a README for services that you exclude, if the project has no compose file.
- `dependents` of a NuGet package counts packages; the number of repositories was nearly always 0.
- The README is shorter; search by meaning moved to docs/configuration.md.
- `chose` says so if the tool was not among the first results of your recent searches.
- The Claude Code plugin reminds subagents too, except those that only read (Explore, Plan).

## [0.23.0] - 2026-12-27

In short: a README that speaks of copies proves no package by its text alone, "use" needs people who use the tool, and tools in
another language than you asked for say so.

### Security
- A README that speaks of copies of its package, or says that it is not in a registry, no longer confirms any package by its text
  alone, wherever the warning stands. 0.22.0 recognized only a warning in the same sentence.

### Changed
- "use" needs people who use the tool: a list or a distribution that names it, 3 dependents, 100 stars, or 1,000 downloads a month
  that are not known to be without dependents. Stars and downloads no longer lift the caution about a repository of less than 90 days.

### Fixed
- A JavaScript tool no longer counts as proven to be written in TypeScript.
- The Maven or Packagist package with the repository's name goes before a side package (`moshi`, not `moshi-kotlin`), and a side
  package is marked as one of several.
- A well-known tool in another language than the need names no longer passes the tools in that language.
- A tool in another language than the need names says so in `warnings`; a row that the judge did not look at is not shown beside
  judged ones; the row of a tool names the requirement that is not proven; `verify` lists the exclusions that a "use" leaves open.
- The verdict names a last release of two or more years ago as a caution, even after a recent push.
- An image tag for one processor (`v5.6.19-arm`) is not given.
- "No copyleft license" stays open for MPL, EPL, CDDL and OSL, which are copyleft for some.

## [0.22.0] - 2026-12-27

In short: a README that warns against a copy of its package no longer confirms the copy, licenses that GitHub does not recognize
are read from their file, and the JSON of a deep search fits its schema.

### Security
- A README that warns against a copy of its package ("do not use `pip install widget`, it is not ours") no longer confirms the
  copy, and a name in the project's own manifest goes before another name in the README.

### Changed
- "use" becomes "verify" if the repository is less than 90 days old and few people use it, or if its signs of use can be bought
  or scripted (stars without any release, downloads without dependents).

### Fixed
- The JSON of a deep search fits its own schema again (`candidates[].judge` with open points), has the verdict before the
  candidates, and says in `hints` when a "use" leaves an exclusion open. With `--no-model` its verdict is null and the result
  incomplete.
- The MCP server explains the verdicts and refuses arguments that it does not know, such as a misspelled `must_not`.
- A package that is confirmed in one registry is named, as not confirmed, also for the other one where the README installs it
  (`squawk-cli` on npm and PyPI).
- A license that GitHub does not recognize is read from its file: `MIT (license file)`, or one that is not open source, with a
  warning (Fair Core License, BUSL). The license of a part of a repository no longer stands for the whole.
- The main package of a repository of several is named, as not confirmed (`@dnd-kit/core`).
- `in_registry` says again that an entry comes from the registry of a project file.

## [0.21.0] - 2026-12-27

In short: a deep search says "use" only after it has read the whole README, and says what stays unproven; the install name is the
package that the README tells you to install.

### Fixed
- A deep search could say "use" although its second look, which reads the whole README, had failed. It now says "verify", and
  the result counts as incomplete.
- Known vulnerabilities of every package that the output names are shown, not only those of the main one.
- Two packages of one name in different registries no longer share facts when the results of several queries are merged.
- The install name is the package that the README tells you to install, not one that it runs once with `npx`
  (`@bull-board/api`, not `@bull-board/cli`); a package whose record has npm's short form of the repository is recognized; and
  one that nobody can confirm is named as "NOT confirmed" beside the confirmed ones of other registries.
- The verdict of a deep search says how many tools lack proof of what the model only assumed ("for a team"), and names the tools
  with every point proven if the first one is not among them. The row of a tool keeps its open points after the second look.
- "date library, not moment" gets the note that conditions were not checked, as "without moment" did.
- An archived tool with over a million downloads a month is named above the list, as one with 5,000 stars was.
- In a terminal a description may take two lines, and a call without a need shows an example.
- One malformed item in a registry's answer no longer removes the whole registry.
- Searches that wait for GitHub's quota no longer hold up all other sources.

## [0.20.0] - 2026-12-27

In short: downloads and Homebrew installs are now those of the package that is named, an odd address in one README no longer
costs a deep search its verdict, and "no internet needed" proves "works offline".

### Security
- An odd address in one README (`https://[your-domain]/docs`) removed the verdict of a whole deep search. It now costs only
  that page.
- The registry file of a cloned project can show at most five matches, and none with a very long address.

### Fixed
- Downloads belong to a package: those of a stranger's npm package that names the repository are no longer shown as the use of
  the tool, and the output says whose downloads it shows if they are another package's.
- Homebrew installs are those of the formula that is named, and its deprecation is no longer lost.
- An npm package whose current version is a preview (`react-data-grid`) was marked as outdated.
- "No internet access needed" now proves "works offline", so such a tool is no longer placed behind others. Among equally
  proven tools the well-used one comes first.
- Crates have the downloads of the last months from crates.io, not only an old total.
- Two web finds of one name in different registries: the second is counted and named as left out, not dropped silently.
- A mistyped `BUILTALREADY_WEB` or `BUILTALREADY_JUDGE_FAMILY` makes the result incomplete instead of being ignored.
- A failed download of the Homebrew index is not repeated by every step of a search.

### Added
- Each release has a `constraints.txt` with the tested dependency versions; SECURITY.md shows how to install with it.
- A quick search warns if the topics of a tool name what the need excludes, and it says that conditions were not checked for
  more wordings ("honouring …", "supports …", "in node").

## [0.19.0] - 2026-12-27

In short: update. A repository that was closed since the last search stays out at once, the install name is the project's own
and not a stranger's, and a deep search no longer calls a tool proven that starts what you excluded.

### Security
- A repository that was public when a search read it and was made private since is now left out at once. 0.18.0 trusted its
  own record of it for up to a week, so its README could still be read with your `gh` login and sent to the model provider.
- `status` cleans the folder names it prints, more invisible characters are removed from texts of others, and links to old
  site-local and multicast addresses are not followed.

### Fixed
- Without a model, "x without zod" listed zod first. A well-known tool that the need refuses is now neither searched for nor
  listed.
- A deep search counted tools as proven "for every stated requirement" whose texts say nothing about an exclusion. The verdict
  now says how many leave one open, and a tool whose compose file starts the excluded service (`--must-not "requires
  ClickHouse"`) no longer counts as proven.
- The install name could be a stranger's npm package that has the repository's name (`background-removal-js`) although the
  README names the real one.
- Two tools of the same name that both fit the need: the better known one is taken, not none.
- Rows that do not help with the need are no longer listed after the ones that do; `--all` shows them.
- A scoped npm package that the model names (`@t3-oss/env-core`) becomes a candidate instead of a name "not checked".

## [0.18.0] - 2026-12-26

In short: update. Private repositories stay out of a search altogether, small and new tools no longer drop out of it without a
word, and a license comes only from a package that the project still publishes.

### Security
- A private repository that your `gh` login can see is now treated as if it did not exist. If a public package or link named
  one, a deep search could send its README to the model provider (all versions before this one).
- A README with thousands of broken links could stall a deep search for minutes.
- A note in a project's registry could put a live link or picture into the result table.
- The command that a missing extra suggests installs your release, not the unreleased `main`.
- The plugin's reminder kept your search texts in a second file; it now keeps fingerprints and deletes the old file.

### Fixed
- A list that quotes "this library is not maintained" as a rule was itself marked as given up, and the warning was cut in two
  in the JSON.
- "No sign of use" is not said of a lower row whose use nobody looked up.
- Small and new tools left the model's check without a word when two of them were gone or GitHub did not answer.
- When the registry record of the main package could not be read, a side package was offered in its place.
- The license comes only from a confirmed package that the project still publishes (convoy showed the one of 2023), and
  the warning "unclear license" stays otherwise.
- The total downloads of a crate that the project left behind are no longer shown as its use.
- The MCP server tells its version.

### Added
- `created`, the day of the repository, in the JSON; a deep search warns of a project that was changed only in its
  first weeks.
- A warning for a repository of a few weeks with many stars but no release or package.
- A warning for a package with many downloads but no dependents and hardly a star.

## [0.17.0] - 2026-12-26

In short: a deep search with an exclusion needs a third of the GitHub searches, licenses and usage are those of the package you
install, and an incomplete result says which part is missing.

### Fixed
- A deep search for a need with an exclusion or in another language ran up to 11 GitHub searches instead of 4.
- A source that failed for one query of the model counted as missing for the whole search and could make the verdict
  "inconclusive".
- An error in one extra channel no longer ends a finished search; it becomes a note.
- A judge that did not run is named in `incomplete_reasons` also if the web search was incomplete.
- A RustSec notice that a crate is unmaintained was counted as a vulnerability (structopt).
- A package that lets you choose between licenses shows both ("MIT OR Apache-2.0"); GitHub shows only one, and a license rule
  could reject the tool.
- Usage is that of the package with the repository's name, if the README installs a new alias (react-day-picker).
- An internal package is not offered as the one to install; `one_of_several` in the JSON marks a package that may be a part.
- Rows that only Homebrew knows have their package, and a warning if Homebrew calls the formula deprecated.
- An outdated package is listed after the current ones and the container images.

### Changed
- A need that was read as one search term says so above the list. The verdict of a deep search has one line for each kind of fact,
  also in a pipe.
- `status` prints `~` for the home folder, so that its output can go into a public issue.
- `build-hubs --hub NAME` says how many entries the list gave and fails if there are none.
- The skill and the MCP server explain what an incomplete result means. The README says how to update.

## [0.16.0] - 2026-12-26

### Added
- A deep search looks in a project's documentation folder for the page that names what a condition asks for ("OIDC",
  "PostgreSQL") if the README does not (at most 6 GitHub code searches).

### Security
- Model programs keep your profile folder and proxy; a model that a variable routes to a gateway, Bedrock or Vertex is not asked.
- Notes in a project's registry are cut to 200 characters and marked as the project's in every view; its file cannot drop a
  license that you refuse. Hidden variation selectors are removed from outside text.
- The plugin installs the last release, not the newest state of the main branch.

### Fixed
- Downloads and dependents are those of the package to install, also if a part of the project has more (remix, jest).
- "MIT AND OFL-1.1" is shown and judged as stated, not as a choice between the two.
- The package whose version badge a README shows goes before another one in its install example (t3-env), and badges are no
  description.
- Code in TypeScript meets "has TypeScript types".
- When two queries miss a wording for different reasons, both reasons are shown; a registry source with "/" in its name that
  fails makes the result incomplete.
- A tool that was found is not listed as "could not be checked" under a slightly different name.

### Changed
- Cached answers of models are deleted after 30 days; before, they were only not used any more.

## [0.15.1] - 2026-12-26

### Security
- A cloned project could run its own code: the MCP server and the semantic index started `python -m builtalready` in the
  current folder, where a folder `builtalready` of that project came first. All versions before this one are affected.
- SECURITY.md says what a result does not prove, what stays in the cache and which version the plugin follows.

### Fixed
- Well-known tools that do the job no longer fall behind small ones after the first three rows.
- An old package of the same name by somebody else gives no download counts (linkding), and an unproven package puts its
  vulnerabilities on a tool only if there is no proven one.
- A package whose registry record links only to a sponsors page is shown, as not confirmed.
- The license of the Homebrew formula stands in where GitHub's is unclear.
- "Docker is optional" breaks no exclusion of Docker, "deprecated" proves no support, and a list entry about another product
  is no requirement.
- A failed read of the counts is no "no sign of use", and a locked or full temporary folder no longer ends a search.

## [0.15.0] - 2026-12-26

### Security
- A registry that a cloned project brings along is shown as the project's, not as "your registry", its text cannot be Markdown,
  and `--json` has a `scope` for it.
- Two patterns took minutes on a hostile README (blank lines, open brackets); all are linear now, and long READMEs are cut.
- Release files are built without any rights and with a pinned, hashed build backend; another job signs and publishes them.

### Changed
- The package facts are those of the package to install, not of the most used one in the repository's main language: jellyfish
  (PyPI, not its old crate), Levenshtein, rrule. Numbers of another package are always marked "counted for …".
- A package that the project names and whose registry record names no repository (filepond) is shown as not confirmed.
- `help <word>` that is no command stops with a hint and does not start a search. The list in the terminal has a shorter end.
- A deep search says "calls itself alpha" and gives `verify`, not `use`, for a little-used project that says so.
- A release needs a commit that passed all checks on `main`, and GitHub shows it as the latest one.

### Fixed
- An unclear license keeps its warning if the package record says only "UNKNOWN" or "Other"; Homebrew rows have a license.
- The command in CONTRIBUTING.md that looks up a curated list no longer crashes without an index or leaves an empty one.

## [0.14.0] - 2026-12-26

### Added
- The MCP tool `find_existing_tools` takes `must` and `must_not`, describes each input and is marked read-only.
- Each candidate in `--json` has `warnings`: what speaks against it, apart from the neutral notes. The list in the terminal shows
  the language.
- A project that gives itself up ("DEPRECATED: …" in the description, "this project is no longer maintained" at the top of the
  README) carries the warning `given up, says the project` and moves down like an archived one.
- "Actively maintained" as a condition is decided by the dates of the last push and release, not by what the README claims.
- In a deep result the row of a tool names the exclusions that no text settles (`fit (open: not: requires PostgreSQL)`).
- `docs/agents.md` and the skill say what a search sends, what it costs and how to allow it in Claude Code.

### Fixed
- A package that the project has left behind (a test version of 2023 on npm for uptime-kuma) is marked `outdated`, stands last
  and lends the project no download counts and no vulnerability warning. The warning names the package and version it is about.
- Tools in any language are also looked up on npm and PyPI by their name: Pagefind (Rust) shows its signed npm package.
- "No license detected" for projects that state the license only in their package: the license of a confirmed package is shown.
- The usage says which package was counted if it is not the one to install. Rows that joined the list late have counts too.
- A condition that came twice ("written in Python") stands once.
- The install name: a signed, current package goes before an unproven one that only has the likely name (hey-api, Prisma, tRPC), an
  abandoned one without proof is not shown, and a project that moved to another repository of its owner keeps its package
  (inversify). On 60 known projects the right name is shown for 55 instead of 50, a wrong or partial one for 3 instead of 10.
- Known vulnerabilities of Go modules are read; before, they were neither read nor reported as unread.
- A registry that cannot be read no longer hides the packages found in another one, and is named in `unavailable`.
- The license of a package record is shown as stated when ecosyste.ms guesses another one: madmom `BSD, CC BY-NC-SA` (not
  BSD-3-Clause), Liquibase `FSL-1.1-ALv2` (not CERN-OHL-W-2.0).
- A Go module with several major versions has the release date of the newest one; disabled Homebrew formulas and casks are not
  offered.
- Among tools with equally many open conditions, those without a sign of use come last. A name that became a candidate is no
  longer listed as unverified too.
- One failed read (README, a guessed name, an old repository name) no longer hides a package that another read has proven, and a
  rename that could not be checked is reported instead of counting as "no".
- "Usable from Node.js" no longer also demands "written in Node.js", which put engines in Rust with Node packages behind.
- Two contradicting proofs for one condition are a conflict whatever their order; an unticked task ("- [ ] offline mode") proves
  nothing.
- Two rows of a renamed repository merge with everything both know (downloads, Homebrew, lists), not only their sources.
- A deep search whose judge gives no answer orders the list by the relevance check that it already had; an error while reading
  the risks no longer discards the verdict; nearest parts stand first when nothing fits.
- "needs Kafka" is no longer read out of a sentence about other tools.
- Wrong names in `build-hubs` and missing data files end with exit code 2, as documented.
- `builtalready help <typo>` and `<typo> --help` no longer start or announce a search; `chose` does not say "noted" while the
  history is off.

### Changed
- Among tools that fit equally, one in another language than the need names stands last, unless the language's registry has it.
- Without a model, a candidate of the extra channels needs half of the need's words: in 20 sentences the right tool was in the
  top 10 for 14 instead of 12, none lost. The result says that it is weaker without a model.
- One line says so when no candidate does the whole job (`hints` in the JSON).
- The verdict of a deep search stands in lines at a terminal, and says `USE, 1 exclusion NOT PROVEN` when that is so.
- `match: yes` reads "likely, by its description". A well-known archived tool that stands further down is named (MinIO), and
  "no license detected" becomes "no license file (the README says MIT)" where that is so.
- `status` ends with what there is to do; `setup --dry-run` says which files are there already.

## [0.13.0] - 2026-12-26

### Security
- Private repositories that your `gh` login can see are never candidates. Before, GitHub could return one in a search, and its
  name went to ecosyste.ms and, with a model, into the prompt.
- `gh` is always asked about github.com. Before, with a GitHub Enterprise login or `GH_HOST`, internal repositories of a company
  could become candidates.
- Codex starts without your own configuration, so the judge cannot reach your MCP servers, and an answer is dropped if a tool ran.
  A model or provider set in your Codex configuration is no longer used here.
- Behind a proxy, links from READMEs to names of your own network are not opened either.
- The documented install commands name a release instead of the newest `main`.
- The files of a release carry a signed proof of the workflow run that built them (`gh attestation verify`).

### Fixed
- **JSON `schema_version` 2:** an exclusion that a tool keeps no longer reads like its opposite. For "must not be GPL" an MIT tool
  had `GPL-licensed` as `met` and `proven`; now `evidence`, `judge.details`, the verdict line and the quotes say `not: GPL-licensed`,
  and `evidence` has a `kind` (`job`, `must`, `must_not`).
- The MCP server answers a failed call with a tool error (`isError`) in its own terms. Before, a failure looked like a result and
  named command line options.
- Go and Java tools showed the use of any of their packages, often 0 dependents: bbolt has 124,846. The most used one is read now.
- A search is no longer silent for long: at a terminal every stage says about every 8 seconds that it is running, with a count
  where there is one (`enriching: 17/43`). The same line does not come twice.
- A need that counts as one search term ("retry library for python") asked no model without a word. The result (`model` in the
  JSON) and the progress lines say so now, and the help explains it.
- With `--json` a wrong call left standard output empty. It prints an object with `error` there now (`docs/json-output.md`).
- Ctrl-C while the search is still loading also prints "INTERRUPTED, no result".
- The package that the README installs under the repository's own name goes before the manifest of a part: `docling`, not
  `docling-slim`.

### Changed
- The Markdown table (a pipe) says per candidate whether it does the job, as the terminal list does.
- When a need states conditions, a quick search no longer says "Does the job": the heading says that they are not checked.
- `builtalready help` and `builtalready help <command>` print the help. A single word that is nearly a command (`statsu`) stops
  at a terminal with a hint instead of a slow search; `builtalready find <word>` searches for it. Programs get their search as before.
- An error comes first, with the option that was probably meant, then one line on where the help is. A call without arguments says
  what to type. `news --days` names its range.
- `--help` lists the commands first and the options in groups; those of measurements moved to `builtalready exam --help`.
- `--version`, `--help` and `status` answer in about half the time or less.
- `setup --dry-run` says what each file is for, how big it gets and where it goes.
- The plugin's reminder to note a choice comes once per search, not twice.
- The documents, the skill and the MCP server give realistic times: a quick search 20-60 seconds, a deep one 2-4 minutes, and to
  allow 10 minutes.
- A quick search marks a tool whose known license contradicts a license rule of your `builtalready.toml` or a `--must`/`--must-not`:
  `license AGPL-3.0 contradicts your license condition`. The order stays.
- `incomplete`, `incomplete_reasons` and `conditions_checked` stand before `candidates` in the JSON, so a cut output still has them.
- A search without the local catalog says so, and how to build it, in the JSON too (`hints`). The lines below
  the list avoid internal words.

## [0.12.0] - 2026-12-26

### Added
- builtalready is open source under the MIT license.

### Changed
- A repository with fewer than 50 stars and only one or two dependents counts as little used and stands after the used ones of
  its group: those are often the owner's own repositories. In 36 searches, 30 of them from real use, the first ten changed in 6
  and the first place in none.
- The code is easier to read and to change: modules grouped by subject, typed candidates and results, a map of the code in
  `docs/architecture.md`. Nothing that you can call or read has changed.
- The README is shorter; what the plugin, the skill, `init` and the MCP server do for coding agents is in `docs/agents.md`.

### Fixed
- Web finds that could not be checked (GitHub refused, say) are named, and too many of them make the result incomplete. Before,
  they vanished and the result could say that there is no such tool.
- A small tool whose downloads could not be read is no longer marked `no sign of use` and moved down: unknown is not unused.
- `builtalready setup` goes on when one step fails (a service that is down, a full disk), names it and ends with exit code 2.
  Before, one outage kept the later files from being built.
- On Windows a README with Windows line ends came back from the cache with an empty line after every line, so the judge could read
  other parts of it in a second search.
- A Stack Exchange answer in another form stops the download at once instead of using up the requests of the day.
- `BUILTALREADY_DEBUG=1` shows where an unexpected error happened; the note names the field that an answer lacks.
- A README or project file with Windows line ends lost the commands that go over several lines, and with them packages and
  container images.
- A tool with few stars whose use could not be read is not recommended with a plain `use`: the verdict is `verify`.
- Ctrl-C ends `setup` during every step, and every command without a traceback (exit code 130).
- With `--json` the message about an incomplete result names `incomplete_reasons`, not the first line, which is `{` there.
- A crate with few stars but many downloads in total is no longer marked `no sign of use`.
- `slugify` on PyPI and `slugify` on npm are two web finds; the second one was lost. Two packages of one name in npm and
  crates.io no longer mix their descriptions.
- `full_readme` is true only if the full README was really read.
- Several searches at once lose fewer GitHub results. When other processes had used up the 30 searches a minute, every
  call slept 30 seconds, whatever the reset time, and sleeps at the same time were added up until the wait budget was gone. Now
  the reset time is read and a search waits for it once. Six processes with 8 calls each: 20 of 48 calls lost before (with 20 of 30 left at the
  start), 0 after (with 30);
  the slowest took 64 seconds instead of 32, because it now waits until the quota is really back.
- On Windows a search opened console windows that flashed on the screen when it was started by a program without a console: the
  programs that builtalready starts now get none.
- On Windows the time zone in a usage limit message ("resets 4pm (Europe/Istanbul)") was ignored, because Windows has no
  time zone names: the `tzdata` package is now installed there.
- A Go module such as `modernc.org/sqlite` was taken for a GitHub repository, reported as not found and removed from the
  result.
- A package found by the web search lost its GitHub measures if its registry writes the repository as `www.`, `git+https` or
  the address of a folder. An address with an anchor (`#readme`) in your registry is recognised as its repository.
- Exams count calls to the reserve model, and model calls on Windows and in the macOS sandbox, as model calls; fresh answers
  were reported as cached. Runs with and without `BUILTALREADY_RELEVANCE=0` or `BUILTALREADY_RESERVE=0` are no longer
  compared.
- An unknown model family is an error; before, Claude answered in its name.
- The table column "open issues" is now called "open issues + PRs": GitHub counts both.
- "go back" or "node graph" no longer limits the search to that language, and neither does a language that you exclude ("a wiki
  without java").
- `/dev/null` as a path switches configuration, history and caches off on Windows too, as documented.
- The list in a terminal shows the package of all ten candidates, not only of the first three.
- When the judge gives no answer, the result says that the stated conditions were not checked.
- `news` reports a repository for every in-house part that it fits, not only for the last one.
- Windows: a program that runs out of time is always ended with everything it started. On a busy computer the command could
  wait without an end.
- Comments in a README, which no reader sees, no longer count as proof of a condition and name no package or image.
- The downloads that npm or crates.io give are shown in the usage column. They were known, but the cell said `?`.
- Two runs of `build-needs` at the same time no longer disturb each other.
- The reminder after a search no longer misses a record that starts exactly where its reading of the history begins.
- After an upgrade that reads one more fact from GitHub, answers stored before are read again. Until now the new fact could
  stay `?` for up to 7 days.
- `build-hubs` stopped, and named a rate limit, when an unrelated network error had "429" somewhere in its text.
- `exam` and `--golden` refuse options that they would ignore, and an unknown `--area`. Before, they measured something else than
  what was asked for.
- A tool with few stars that curated lists, Homebrew or Debian name is no longer marked "no sign of use" beside "2 lists".
- "doesn't need Docker" and "don't use Redis" count as conditions, like "does not": a quick search says that it did not check them.
- `setup --embeddings` without the needed extra says so at once, not after the first build.
- `build-hubs` no longer takes a list of files that GitHub cut short for the whole list; the files it lacks were deleted.
- `builtalready history` skips a record that somebody edited into another shape, instead of ending with a traceback.
- The terminal shows a new name (`moved:`), a mirror and `lives at` as facts, no longer behind `!`, which marks warnings.
- An answer of a search service in an unexpected shape is named as a failed source. It counted as "nothing found".
- A usage limit of milliseconds ("try again in 245ms") no longer blocks a model for hours, "11.054s" and "1.5 hours" are read, and "resets 11:58pm" just after midnight no longer means the next evening.
- `news` counts a repository that GitHub did not let it read as not measured, not as "not on GitHub", and a missing fresh catalog no longer makes every run incomplete.
- The number of curated lists stays when the package facts of the same tool cannot be read.
- The configuration page says how to remove the tool and its data.
- The test suite passes with all extras installed.

### Security
- `gh` sent GitHub a usage event with a device id for every call that builtalready made (the default since its telemetry was
  added). It is now off for these calls (`GH_TELEMETRY=false`), unless you set `GH_TELEMETRY` yourself.

## [0.11.2] - 2026-12-25

### Security
- The same owner and name on GitLab or Bitbucket no longer confirm a package alone (0.11.1): somebody could take a
  GitLab project's name on GitHub and have a copy shown as the real repository. An older version of the package must
  name the GitHub repository too.

## [0.11.1] - 2026-12-25

### Fixed
- A project that moved from GitHub to GitLab or Bitbucket under the same owner and name gets its own package (npm's
  `libphonenumber-js`), not a stranger's old fork that still points to the GitHub repository.
- The row of an npm package leaves when a repository row has it as its confirmed package: one tool, one row.

## [0.11.0] - 2026-12-25

### Added
- In a terminal a search now prints a readable list instead of the Markdown table with 13 columns: three lines per
  candidate (name, stars, license and last push; what it does; use, last release and packages), plus warnings (`!`),
  the judge's label, your registry's status and the address where they apply. It shows 10 candidates (`--all`: every one)
  and fits the width of the terminal, at most 120 columns. An incomplete result says so in the first and in the last line.
  Pipes and files still get the table. Bold and yellow go away with `NO_COLOR`, with `TERM=dumb` and on
  Windows outside Windows Terminal.
- That list says why the first ones are first: after the relevance check of a quick search the candidates stand under
  "Does the job", "Does a part of it" and "Does not fit, or not checked".
- A need of several words works without quotes: `builtalready csv diff viewer`. After an option that takes a text
  (`--job`, `--must`, `--must-not`, `--in-house`), with `--exam` or `--golden`, and beside a quoted text it is refused,
  because it would be unclear what belongs together.
- A single word that is nearly a command (`builtalready staus`) is still searched for, with a line on standard error that
  names the command.
- A search without a judge says when the need states a condition ("must support German", "without Docker") that nobody
  checked: a line under the query in the list and the table, and `conditions_checked: false` in the JSON.
- `--table` prints the Markdown table in a terminal too; it cannot be combined with `--json`.

### Fixed
- `--no-model` and `BUILTALREADY_NO_MODEL` also keep the need away from the web search of the models: with `--deep` or
  `BUILTALREADY_WEB` both model families were still asked on the web, although the result said that the model was off.
- "1 lists" and "1 dependents" are now "1 list" and "1 dependent" (table, list, and in the JSON the fields `usage` and
  `sources`).
- The Unicode line and paragraph separators (U+2028, U+2029) in a text from outside become spaces, as other line breaks
  do, in every output.
- A README that is a symbolic link in its repository (`colinhacks/zod`, `vercel/next.js`) was read as the path it points
  to. GitHub is now asked whether the file is a link, and then the real text is read. A text that an earlier version
  stored is read again if it is one line that could be a path. A linked documentation or manifest file counts as absent.
- The latest version of a Maven package with a suffix such as `33.8.0-jre` was taken for a preview: `google/guava` got the
  release date and the known vulnerabilities of version 23.0 from 2017.
- `packages` shows the Homebrew formula with the repository's name instead of a more installed side formula
  (`grafana/loki`: `loki`, not `logcli`), the same among casks; of the formula and the cask chosen this way the more
  installed one is shown.
- Manifests and compose files that GitHub gave no answer for, or only a part, are named in `unavailable`
  (`packages/manifests`, `images/compose`); before, they looked like files that do not exist.
- A Scorecard that could not be read for a row that moved into the first rows late is a note in `unavailable`
  (`deps.dev/<name>`) instead of nothing.
- A README with thousands of install commands on one line no longer takes minutes to read.
- "Telemetry cannot be disabled" (turned off, avoided, removed, skipped) was read as "there is no telemetry".
- "Windows is unsupported", "Windows support is missing" (unavailable, dropped, planned, on the roadmap), "lacks Windows
  support" and "fails to work offline" no longer prove the thing they deny.
- A quote that ends before the denial ("Windows support" from "Windows support (experimental) is not available") proves
  nothing: the rest of its sentence in the README counts.
- The exclusion "built with Electron and React" or "made with an Electron shell" is broken by the topic `electron` again.
- The words of a sentence after an install command ("pip install foo to get started") are no longer package names.
- One invalid byte in the local history no longer silences the reminder to note a choice.
- GitHub topics no longer make a condition met that the judge called violated, in the first or the second look: a tool with
  the topic `windows` got `use` although its README says "Windows support is not available due to missing drivers".
- `npm install --global is` names the package `is` again.
- A violation that the judge reports but whose proof fails no longer goes unmentioned: the tool gets `verify` instead of
  `use`, and `judge.details.verify` names the condition. It is not eliminated by it.
- "Windows support is not slow" no longer counts as a violation of "supports Windows".
- A tool that the judge cleared with a quote from its text is not eliminated by a GitHub topic such as `electron`.
- A license condition with a version is compared with the version: "Apache-2.0 license" is not met by Apache-1.1.
- A README with a long run of spaces no longer takes minutes to check, and an invalid character in it (a lone surrogate) no
  longer stops the search.
- A broken catalog file no longer stops a search when the semantic index is installed; that channel closes with a reason.
- Several npm packages of one scope that a README only lists with badges are no longer shown as `confirmed_by: "readme"`:
  for `clauderic/dnd-kit` that was the first one of its table, the inner `@dnd-kit/abstract`.
- A cut, empty or failed answer of the fresh catalog's source stops the build with the reason and the old file stays;
  before, it replaced a good catalog with a part of it and reported success.
- A download whose connection closes before the announced length is an error; before, it counted as complete.
- `setup --embeddings` resumes an interrupted download, unpacking or computation; before, the folder alone counted as a
  finished index and the step was skipped. A torn temporary file of such a run no longer turns the index off.
  `status` shows an index without any part as missing.
- `news` counts tools as shown only after the output was written; before, a failed `--output` hid them for a year. A file
  that cannot be written, or whose folder is missing, is a message (exit code 2) and no traceback.
- `build-hubs` keeps the entries of a list or data file whose new answer has none, and says so; before, it deleted them
  without a word.
- An exam asks an unmeasured oracle arm again; before, it said "retried" and kept the first result.
- A second build of the same data file ends at once with a message; before, one of the two failed with a SQLite traceback.
- `status` and the line under the results show the age of the data in the fresh catalog (`data of 2026-11-19 (35 days
  old)`); before, they showed the age of the build. `status --json` has the new fields `data_date` and `data_age_days`.
- `builtalready mcp`: a search ends when the client cancels the call or closes the connection, and when the server is
  stopped (SIGTERM, Ctrl-C, closed terminal), with every process it started, also one that ignores SIGTERM. Before, it
  ran on for up to 15 minutes and used model and GitHub quota.
- Closing the terminal during a search ends the model and `gh` processes it had started; before, they ran on.
- A second Ctrl-C no longer breaks the shutdown: before, a traceback came and the command waited for running reads, or a
  child process that ignores SIGTERM stayed behind.
- An argument with an invalid byte (a query, a `chose` note) is read with `?` in its place; before, the command ended
  with a traceback, without the result and without its history record.
- `builtalready history` no longer loses records with a line separator (U+2028, U+2029, U+0085) in their text, and one
  byte that is not UTF-8 costs at most its own line, not the whole history.
- A homepage with an impossible host name (an empty part, or one over 63 characters) fails at once instead of after 32
  seconds with a traceback on standard error.
- A configuration or registry file with extremely deep nesting, and a `.claude/settings.json` with half a surrogate pair
  (`init`), stop with a message and exit code 2 instead of a traceback.
- The messages about a missing extra (`mcp`, `embeddings`) give the full install command from GitHub; before, they named a
  package on PyPI that does not exist.
- A condition that only mentions open source, proprietary parts or a license ("supports open source LLMs", "requires a
  proprietary API key", "detects GPL dependencies") was decided from the tool's own license, against its README.
- A GitHub topic proved the opposite of a negated condition: the topic `docker` met "no Docker".
- A README sentence with "cannot" counted as proof of what it denies: "It cannot work offline" met "works offline"; now it
  breaks that condition.
- "Windows support is not available yet" counted as proof of Windows support, as a whole sentence and cut before its "not".
- A language or platform you asked for was dropped without a word when an exclusion only mentioned it (Python with
  "requires Python 2").
- GitHub topics proved conditions that they only resemble: `export` met "PDF export", `javascript` met "runs on Java"; and a
  topic such as `cloud` eliminated a tool under the exclusion "based on a cloud service".
- An answer of Codex with a wrong shape that spoke about rate limits marked Codex as at its usage limit for 15 minutes.
- Package names were read from the line after an install command and from option values (`npm install` followed by
  `npm run dev` gave `npm`, `run` and `dev`; `pip install -r requirements.txt` gave `requirements.txt`).
- A lone surrogate character in outside text reached the output, where it cannot be encoded.
- An open license met the condition "not open source", and a quick search with `--must` or `--must-not` did not say that
  it left the condition unchecked.

## [0.10.0] - 2026-12-20

### Added
- `builtalready init [DIR]` puts the tool into one project for Claude Code without a plugin in an agent profile: it
  writes the skill to `.claude/skills/builtalready/SKILL.md` and adds the plugin's hooks to `.claude/settings.json`
  (created if missing; other keys, hooks and their order stay). A hook is ours only when its command is exactly a text
  that builtalready ships or shipped; any other hook stays, also one that mentions builtalready, and ours is added beside
  it. A second run changes nothing and says so; an older skill or hook text of ours is replaced by the installed one,
  and a second copy of our hook goes (it stays where its group has keys of its own, such as a matcher). It refuses an
  agent profile (the home folder's `.claude` or `CLAUDE_CONFIG_DIR`), a link or junction that leads out of the project
  folder, and settings that are not valid JSON, with a message and before anything
  is written. One line per file (created, unchanged, or what changed); a file that could not be written is named on
  standard error and means exit code 1. Before, the README asked to copy the two files by hand. The package now carries
  the skill and the hooks (built with hatchling, from their places in the repository; git keeps one copy).

### Fixed
- A quick search shows one row for a tool that was shown twice: as its repository and as a name-only row of a
  Homebrew formula whose homepage is the project's own site (`likec4/likec4` at 2 and `likec4` at 3). The Homebrew
  index now keeps the registry package that a formula is built from (an npm tarball, a PyPI source file, a crate); in
  the last step of a quick search a repository row whose confirmed package it is shows the formula (`likec4 (brew,
  Homebrew index)`), and the rows of the formulas built from it leave and give it their installs. A name or a shared
  homepage is no evidence: `iperf` (iperf2) stays beside `esnet/iperf` (iperf3). The pair can still show when the
  repository row's package is not confirmed (only the first ten rows and the rows that move into them are read) and in
  a judged search (`--deep` unless `BUILTALREADY_JUDGE=0`, or any search with `BUILTALREADY_JUDGE=1`), which is
  unchanged. The index has a new file
  (`cache/brew-2.json`); `brew.json` stays for earlier versions, so going back to one still works.
- A description from a package registry (npm, crates.io, Homebrew), a curated list, the hub index or the catalog stays
  when the GitHub repository has none; before, the row showed `?` (5 % of the rows completed from GitHub in 24 measured
  searches). GitHub's own description still comes first; an empty or blank one counts as none on either side.

## [0.9.2] - 2026-12-19

### Fixed
- `last_release` now also knows GitHub releases: it is the later of the latest release in the package registries and
  GitHub's latest release (never a draft or a prerelease; tags alone do not count), whichever arrives first. Before, it
  came from package records only, so a tool that releases on GitHub but publishes no fresh package showed an old date or
  `?` (github/spec-kit: June instead of 15 December). GitHub's date comes with the batched read of today's measures (no
  request per repository), so it is there for the rows read live (the first 40, the web candidates, the judge's pool; a
  name the judge adds after that read is read by REST and gets the date from the next run on), never in an exam. A
  measures record on disk without it (kept by an earlier version or written by a single REST read, such as the check of
  a web candidate) is read again by every batched read that needs it until one has replaced it; so the first searches
  after the update read the measures they need as if they were not on disk. A repository GitHub calls gone loses its
  record on disk, so it is not asked again while "missing" holds. When two rows of one repository merge, GitHub's date
  follows the same rule. The confirmed package's date
  still replaces another package's date; GitHub's date can only raise it, and reading a row's measures no longer clears a
  known date. Where GitHub's release is later than the last push, the later date also counts for the note "no update for
  2 years", the score and the demotion of dead tools, as `last_release` always did.

## [0.9.1] - 2026-12-19

### Fixed
- A result no longer lists a repository that GitHub no longer has (deleted, made private or taken down since the local
  catalog was built), shown before with the stale catalog measures. When the batched read of today's measures gets
  GitHub's clear answer for it (a null node with a `NOT_FOUND` error; a failed or partial request, a rate limit or a bare
  null node changes nothing), the repository leaves the candidates, the web candidates, the name guesses, the hub
  neighbours and the judge pool, and joins `not_found` (counted in the line "Candidates not found on GitHub (404),
  dropped"; the result is not incomplete). The answer is kept on disk for one day like a REST 404, so no request is
  added and a repository that comes back shows again the next day. A repository already in `not_found` (a REST 404)
  that an extra channel brings back leaves again (also in the exam), the model's names that the judge may take are
  read live too, and a row that the last order of a quick search moves into the first ten from beyond the live read is
  read then (one batched request, only in that case).

## [0.9.0] - 2026-12-18

### Added
- The Claude Code plugin reminds an agent to note its choice. At the end of a turn (`Stop`) or a subagent (`SubagentStop`)
  whose session searched in the last two hours and noted no choice since, the hook `builtalready remind` names the searches
  and asks for `builtalready chose <name>` (or the MCP tool `note_choice`) or `chose none`. The main agent is asked at most
  twice per search, at two different turns; a subagent once, and only about searches in its own tool calls,
  and the main agent is then not asked about them again, nor while a subagent is still running (a subagent whose own search
  text contains a shorter search of the main agent's is asked about both). Searches and choices in the
  history now carry the Claude Code session (`session`, from `CLAUDE_CODE_SESSION_ID`), so parallel sessions are kept
  apart. Covered are searches by the command line and by the MCP server in a Claude Code session; an MCP server keeps the
  session it was started in, so after `/clear` its searches are no longer matched and get no reminder. What was reminded is
  kept in its own file next to the history (`history.jsonl.reminded`). Only the last 256 KB of both files are read. Any
  failure, an unreadable file, a missing tool or `BUILTALREADY_HISTORY=/dev/null` means no reminder; a stop without a
  search takes about 70 ms.
- `builtalready chose` (and the MCP tool `note_choice`) also takes a package name, as a result lists a tool without a
  repository (`ruamel.yaml`, `@scope/name`, a Go module path such as `golang.org/x/sync`; never `..`); before, only
  `owner/name` or `none`.
- Where a project lives when its GitHub repository is not its home. An archived or mirror repository whose GitHub homepage is
  a project on a short, fixed list of public forges (gitlab.com, the GitLab instances of GNOME, freedesktop, Tor, Arch, Alpine
  and Xfce, invent.kde.org, salsa.debian.org, framagit.org, codeberg.org, sourcehut) gets the quality note "lives at
  <address> (its GitHub homepage, not checked)" and the new JSON field `home`. The address is never requested; only a plain
  https project address passes.
- A repository whose description says that it is a mirror ("Mirror of …", "[mirror]", "Unofficial GitHub mirror") gets the
  quality note `mirror`, or `unofficial mirror`. A mention of a mirror elsewhere or after a negation does not count. Nothing is
  dropped and the order does not change.
- In a search without a judge, up to 5 tool names that the model gave and that no candidate stands for are listed under the
  table and in `unverified` with an empty `url`, so that you can search for them by name; before, they vanished. They are never
  candidates.
- `builtalready schema` prints the JSON Schema (draft 2020-12) of the `--json` output; its `$id` ends with `schema_version`.
  It describes the short form, `--all` and `--in-house`, and says per field whether an unknown value is `?`, missing or (with
  `--all`) empty. The documentation now names what the output already had: the judge's `incomplete`, the evidence states
  `suspect` and `conflict`, ` · archived` in `owner`, the spec's `queries`, `names` and `anchors`, and the parts of
  `searches`, `web` and `models`, and that `url` is missing for a package without a repository on GitHub and without a
  registry page. `builtalready --help` lists the command.

### Changed
- Quick search with a model: among the tools that do the job, and among those that do a part, a repository with under 50
  stars and no other sign of use (10,000 downloads a month, 3,000 for a crate, a dependent, a list, a Homebrew formula or a
  need text) now stands after the others. Registry searches used to put packages with 0 to 3 stars, whose few downloads come
  from mirrors and robots, between tools that thousands use. A tool that does the job still comes before one that does a
  part, and unknown stars (a package without a repository) are no penalty. On 207 recorded quick searches no right tool left
  the top 3 and none lost its first place.
- A quick search with a model now also reads the local catalogs and the hub index with your own text and every query the
  model wrote, not only with the model's first query. Of each of these lists, the first two tools that are not among the
  first 25 rows go to the relevance check after the others (a tool that the check reads already is skipped, not replaced),
  so a tool that only your words or a later model query describe can still reach the list. On 124 recorded quick searches
  this brought the right tool into the check for 2 more questions, added 14 tools to the check on average and took none
  out. The scans read local files only, at most four at a time, while the model's queries wait for the network; with the
  relevance check off (`BUILTALREADY_RELEVANCE=0`) and in a deep search nothing changes.
- The MCP server's instructions name `note_choice`, so that an agent that finds a tool through MCP also records what it took.
- The language filter `javascript` (the word "javascript" or "node" in a query) also keeps TypeScript repositories, in GitHub
  search (`language:javascript language:typescript`), the catalog, the fresh catalog and the need texts; `typescript` still
  keeps TypeScript alone. Measured on 167 recorded query variants with a language filter (15 of them `javascript`): 5
  accepted tools more in the local lists, none lost or moved down, and the lists of every other language are unchanged. A
  condition "written in JavaScript" is judged as before.
- The full-text index of `catalog.db` and `fresh-catalog.db` keeps no copy of its own of the texts it indexes (names,
  descriptions, topics, Homebrew descriptions); it reads them from the rows. Measured on full builds: the catalog shrinks
  from 382 to 262 MB and the fresh catalog from 481 to 323 MB, and 9,448 recorded searches and look-ups return the same
  rows in the same order with the same scores. `builtalready setup` builds the fresh catalog in the new layout the next
  time it runs; for the catalog run `builtalready build-catalog` once. Files of the old layout keep working, and an
  older version of builtalready reads the new files too. A build that fails no longer leaves its temporary file behind.
- The fresh catalog takes a repository with fewer than 50 stars from the ClickHouse data only if it was pushed on or after
  22 October 2024, the rule that the small rows of the dump already followed. Measured: 395,114 rows fewer, none of them
  an accepted tool of the exams, and the recorded searches find the same accepted tools (65 before, 65 after). Such a
  tool is no longer found locally; the GitHub search can still find it. The file shrinks from 323 to 219 MB and `setup`
  downloads 67 instead of 104 MB; the next `builtalready setup` applies it.

### Fixed
- A quick search no longer hangs when another process with the same GitHub login keeps the search quota (30 calls a
  minute) used up. Every search call waited up to a minute for the quota, without a limit for the run: one quick search
  took 39 minutes. Now the quota waits of a search (including the pace between calls when the quota cannot be read) take
  at most 65 s together. From the first wait that does not fit, nothing in the search waits any more: a GitHub search
  call that would have to wait fails at once, without a request (one is still made if the window has renewed); a
  repository or README read is still sent, and only its retry after a quota error is dropped. The search returns what
  the local catalogs and the other sources found, and the result is incomplete (exit code 3) with one reason: "GitHub
  quota waits of this search used up (waited N s, the 30 searches a minute are shared by every process on this login)",
  whichever read met it; with several queries in one run (`--in-house`) only the results made while a wait was refused
  carry it. Each wait still prints its line on standard error. Builders, the news scan and exams keep waiting as long as
  the quota needs. An empty quota whose reset time lies already in the past (the clocks differ) now waits 30 s, as
  after a quota error, instead of sending at once.
- A need in Spanish, Portuguese or German that the language check did not recognise ("Busco un servidor de correo
  autoalojado", "Ich brauche ein Backup-Tool") ran without a model as if it were English, with exit code 0. It now gets
  the reason "a non-English query is weak without a model" and exit code 3. Recognised: 90 of 90 needs of a development
  set in Turkish, German and Spanish (74 before) and 30 of 30 of a sealed set (25 before); English texts flagged: none of
  30, 30 and 783. A request word that is also an English word or name ("busco", "suche", "ich") counts only with a second
  sign of the other language (an article or preposition such as "un", "de", "ein" counts as one), a word in capitals in a
  text that is not in capitals is an acronym ("ICH E2B", "WIR"), and Spanish words that are also English ("para", "que",
  "con", "los", "las") count only when two of them stand next to a word with a non-ASCII letter. A need in capitals with
  the Turkish capital dotted I ("İLE", "İSTEMEDEN") was not recognised as Turkish, nor its negation.
- A usage limit that ended while the model's answer was on its way was read as lasting until the next day: "try again at
  8:07 PM", read at 8:07 PM and some seconds, became tomorrow 8:07 PM, and the model family was left out for up to an hour
  (until the hourly recheck) although it was free again. A clock time of up to five minutes ago is now the end the provider
  named: the family is tried again after one minute.
- A description made only of control or format characters was printed as an empty text; it is now `?`.
- A tool that the model named as `owner/name` and the frozen catalog lacks (a maintained fork, a repository renamed or
  made after the catalog froze, a small one) was lost: dropped in a quick search, and with a spec swapped for a namesake in
  the catalog, often the dead parent (`collectiveidea/delayed_job` became `tobi/delayed_job`). Such names are now read on
  GitHub in the batched request, at the same time as the model's queries: at most 2 GraphQL requests a search (5 names a
  request), none when every name is in the frozen catalog. A deep search's judge does not read again what this check
  answered; when the batched read did not answer (no `gh`, the request failed) it reads the rest one by one by REST, at
  most 8 requests, as before. A repository that passes the gate stands where the model named it, under today's name.
  The gate: not archived, at least 10 stars, at least 50 stars or a push within two years, and a fork only with at least
  500 stars, or pushed later than its parent, or with an archived or deleted parent (on 100 forks sorted by hand: 41 of
  46 useful ones kept, 16 of 54 copies). Every other name is treated as before, except that a name GitHub does not have
  is no longer listed as "named by the model, not checked", and neither it nor a refused one is taken from the fresh
  catalog by its exact name. Only GitHub's NOT_FOUND counts as "does not exist"; another error leaves the name unread
  and nothing is kept. The judge's own check of the model's names uses the same gate (before, it took any repository that
  exists). Measured with the 9 accepted forks and the 7 repositories renamed after the dump as model names: before, all
  16 were dropped in a quick search, and with a spec 5 were swapped and 5 dropped; now none is swapped, and 8 forks and 7
  renamed ones resolve to the right repository. The fork refused (`theredsix/agent-browser-protocol`) is behind its live
  parent with 489 stars (a deep search used to admit it). Without the batched read (the `exam` command, no `gh`) nothing
  changes: 98 recorded name lists resolve exactly as before.
- A tool stored only in the fresh catalog is now found by its name in a search without a spec.

## [0.8.1] - 2026-12-18

The first published version with the changes of 0.8.0: the tag 0.8.0 exists, but its release stopped because two tests
failed on Windows.

### Fixed
- Two tests of the configuration file failed on Windows: one wrote its file in the code page instead of UTF-8, the other
  expected an error for the home directory of an unknown user, which Windows expands without asking. The tool itself was
  right. Pull requests of a release now run the tests on Windows before they can merge.

## [0.8.0] - 2026-12-18

### Added
- **Windows** (PowerShell, without WSL): the search, `setup`, `status` and `history` work; before, every search ended with
  an error when it wrote the history. The test suite runs on Windows before every release. Claude gets no web tools there
  (no sandbox), and a model CLI installed as an npm `.cmd` file only gets arguments that `cmd.exe` cannot read as
  commands; `builtalready status` and the README say so. WSL 2 runs everything.
- A configuration file sets defaults for every search in a project (`builtalready.toml` in the working directory, or above it up
  to the root of its git repository) or for you (`~/.config/builtalready/config.toml`): your own registry, language, platform,
  allowed or refused license families, and, in your own file only, free-text conditions. Conditions become those of the spec,
  so the judge of a deep search checks them; a license rule is decided by GitHub's license field. A quick search lists them and
  says that they were not checked. The result shows which file took part (a line above the table, the JSON field `defaults`),
  a line on standard error names a project file, `builtalready status` lists the files, and `BUILTALREADY_CONFIG=/dev/null`
  turns them off. A project file is data from outside: closed values only (its registry a short relative path of plain
  characters), no links, its registry without `[[sources]]`; an unknown key or a wrong type stops the run with exit code 2.
  Exams and `--golden` ignore the files. See [configuration](docs/configuration.md).
- Your own registry is only read if it is a regular file of at most 4 MB, and its errors reach the terminal cleaned.
- Packages of Hex (Elixir, Erlang) and pub.dev (Dart, Flutter): `mix.exs`, `pubspec.yaml` and the README name them, hex.pm
  and pub.dev confirm them, and a retired latest version or a discontinued package gives a quality note.
- Container images of self-hosted services (`images` in the JSON, after the packages in the table). An image in the
  repository owner's own ghcr.io namespace that has a tag is `confirmed_by: "owner"` ("published by the GitHub owner"); an
  image that the repository's README or compose file names, that the registry has and that carries the project's name is
  `stated_in: "readme"` or `"compose"` and not confirmed. Client libraries, exporters and forks do not get the image of the
  server they talk to or copy, and an image in another namespace needs more than a shared word (the owner is named after
  the project, or the namespace is the owner's or the project's). The registries ghcr.io (also for lscr.io), Docker Hub and
  quay.io are asked from public addresses only and without following a redirect to another host, for at most 3 s and 40
  requests per step; a judged search has two steps (the leading candidate, then the first ten), so at most 6 s and 80.

### Changed
- The agent skill asks to add a library that is taken to the project's own dependency file, and to keep the library when
  it cannot be installed on the spot. In nine new tasks the agent with the plugin searched every time and wrote a median of
  13 lines of its own instead of 49, but in three of them the library was missing from `requirements.txt`. The numbers are
  in the README and in `docs/evaluation.md`.
- The "use" line said "proven for the job and every stated condition", also when a tool's text does not mention something
  that you excluded ("without Docker"). It now says "every stated requirement" and names the exclusions of the first tool
  that you have to check yourself.

### Fixed
- `builtalready status` did not say when the semantic index was on the disk but the package that reads it was missing
  (for example after an upgrade without the extra `embeddings`): every search then ran without that channel and nothing
  showed it. It prints a note now, also with `--json` (`notes`).
- License conditions: a known license outside the requested families (BSL-1.0, CC-BY-4.0) now breaks "licensed under MIT"
  instead of leaving it open; allowing the GPL no longer allows the AGPL (refusing it still refuses both). **A license
  condition is decided by GitHub's license field and nothing else**: when GitHub does not know the license (`NOASSERTION`,
  none), no README quote or topic proves or breaks it, and it stays open. Replayed on 83 recorded deep searches (5 license
  conditions, 184 candidate-condition pairs), 4 states and 2 of 3,477 labels change: two tools without a license on GitHub
  go from "fit" to "job proven".
- A model family at its usage limit was skipped until the end the provider announced, even when the provider lifted the
  limit early (a weekly limit announced for four days later ended after one). Now one call an hour checks again; if it gets
  an answer, the family is used again at once; until then `builtalready status` adds "the next call checks again" to the
  limit. You no longer need to delete the marker file by hand.
- **The download of Stack Exchange questions stored nothing** since 0.2.0: the address of a question was read from a field that
  the API does not have, so `build-hubs` counted the questions as done without keeping one of them. The next `build-hubs`
  starts again at the first question by itself. A page that cannot be read now stops the download with a note instead of
  moving on.
- A link whose text is only "link" was taken as the name of a tool in curated lists.
- A search ended with an error when Codex gave no answer and Claude was not installed. Now that call fails with "claude is not
  installed" and the search goes on without it; on Windows a refused `.cmd` install says to install the `.exe` build.
- On Windows a model CLI is found in PATH with its `.cmd` or `.exe` ending, never in the current directory, and a time
  box or Ctrl-C ends it together with the processes it started.
- On Windows output through a pipe is UTF-8, so names and descriptions in any script print instead of failing.

## [0.7.2] - 2026-12-17

### Changed
- **A quick search takes about 17 seconds instead of 29** (median of six new needs), with the same result: names that the model
  suggests are looked up with the word index instead of reading the whole catalog for each, repositories are read in small
  requests at the same time, and the local indexes are searched while the model's queries still run.

## [0.7.1] - 2026-12-17

### Added
- The Claude Code plugin reminds the agent of the skill at the start of every session. In five small coding tasks the agent
  searched first in all five instead of two.

### Fixed
- The README said that agents with the skill searched in 7 of 8 small coding tasks. Four of those runs also had a line in
  `CLAUDE.md`, and the skill text had been tuned on the same two tasks. With new tasks and the skill alone it is 2 of 5.
- Found by a review of the code by a model of another family; every point was reproduced before it was fixed:
  - "Not yet on Windows; built with Electron" counted as proof that a tool is not built with Electron: a negation in another
    part of the sentence counted. Of 5,122 recorded quotes two are judged differently now, both more carefully.
  - A condition with only short words ("requires GPU", "uses S3") could never be proven as broken.
  - A tool that may break one of your conditions could stand before one that does not.
  - A deep search for a single word, or one that found nothing, ended without a verdict.
  - A Go module of another repository whose name only begins the same was taken as the repository's own.
  - Homebrew apps with another name than the tool were shown first; a wrong date lost the verdict; a failure with "off" in its
    text ("offline") was not reported; a candidate that the judge answered twice was counted twice.
- Without a model, German, French, Spanish, Italian and Portuguese searches now say that they are weak, as Turkish ones did.

### Security
- A link in a README could make the tool ask a server in your own network (the name only had to resolve to it). Such pages are
  now read from public addresses only, also after a redirect.
- Quotes and package names could carry a Markdown link or image into the output.

## [0.7.0] - 2026-12-17

### Added
- The repository is a plugin for Claude Code and for agents that read the Agent Plugins format.
- The agent skill: scan a little-used package with [GuardDog](https://github.com/DataDog/guarddog) before installing it, and
  contribute a small missing feature instead of forking.
- `builtalready mcp`: an MCP server on stdio for agents without a shell (extra `mcp`). A long search sends progress messages,
  so that clients do not give up.
- **`setup` downloads the largest part instead of filtering it for 30 minutes.** The repositories of the frozen dump are one
  file of 98 MB in the data release (ODC-BY, checked by SHA-256), so `setup` no longer needs DuckDB. Anyone can make the same
  file from the source with `builtalready build-repositories`.
- `setup --embeddings` downloads the semantic index (228 MB) instead of computing it for 80 minutes. It is half as big on the
  disk: 8-bit numbers give the same first result and 98 % of the same first 40.
- `setup` starts with the downloads and says that you can search meanwhile: from nothing to the catalog and the semantic index
  took 80 seconds, everything but the index of curated lists 2.5 minutes, that one another 28.
- 335,000 more small repositories in the fresh catalog: those of the dump with 10 to 49 stars, a description and a push in its
  last two years. Of the lesser-known tools of the exams that no local file had, half are now there. To get them, run
  `builtalready setup --renew`.
- A reserve model for suggestions when Codex and Claude have both reached their limits: Google's Antigravity CLI, if it is
  installed (6 to 10 seconds). It never sees text of candidates, because its tools cannot all be switched off.

### Changed
- **Quick search orders by what does the job.** After the search, one short model question (about 4 seconds) sorts about 60
  candidates by name and description: the first 25 and the best of the small-tool and semantic channels. `match` in the JSON
  says `yes`, `part` or `no`. A tool that the model names outright counts twice. On the recorded lists of 45 lesser-known
  tools the right one is now first 38 times instead of 25. For 24 queries that agents really typed, the first five hold 78 %
  of the fitting tools they could hold instead of 37 %. `BUILTALREADY_RELEVANCE=0` turns it off.
- A deep search looks at about 70 candidates instead of 54, but the judge reads only those that the relevance check keeps,
  about 15. None of 43 right tools was lost by the check. Among equal candidates one that does the whole job comes first.
- The second look follows the README's link to a documentation site and takes the paragraphs about your conditions instead of
  the first 3,000 characters of the home page.
- Without a model the semantic index, if it was built, takes part in a quick search: 10 of 22 lesser-known tools in the top 10
  instead of 6.
- "use" is no longer said about a tool that hardly anybody uses or maintains, even if its README proves every condition; the
  verdict is "verify" and says why.

- With a model and the local catalog a search makes 4 GitHub searches instead of 8, so several searches at the same time wait
  less for GitHub's limit of 30 a minute. On recorded needs the other four had found nothing that the local files lack.

### Fixed
- Search terms: every word that ends in -ly was dropped as an adverb (Calendly, Plotly, anomaly, weekly); "open source" was
  searched as two words and brought the most starred repositories of GitHub; words with a hyphen (self-hosted, real-time)
  never matched the text of a candidate.

## [0.6.0] - 2026-12-17

### Added
- What to install: `packages` names the package of the first candidates for Homebrew, npm, PyPI, crates.io, Go, RubyGems,
  Packagist, NuGet and Maven, and says why it belongs to the repository (its manifest, its README, the Homebrew index, a
  signed origin) or that nothing confirms it. On 44 repositories not seen before, this is right for 43; the most downloaded
  package, which was used before for vulnerabilities and usage, was right for 31.
- Usage and release dates for Ruby, PHP, .NET and JVM projects.
- The judge's second look also reads the first page of a tool's documentation in its repository. paperless-ngx was 15th for
  "document management with OCR …", because its README leaves the features to the documentation; now it is first, with quotes.
- A local history: `builtalready history` lists your searches and what came first, `builtalready chose <owner/name>` notes
  what you took. Nothing is sent; it answers how often a search leads to a tool that is used.
- `--version`; `schema_version` and `candidates_total` in the JSON.
- `builtalready status` and the first progress line say which model is at its usage limit; a deep search says at once when no
  model is free.

### Changed
- **The JSON is short by default**: the first 10 candidates without empty fields, about 10,000 characters for a quick and
  16,000 for a deep search instead of up to 380,000. Agents cut the long output and saw only the first candidate.
  `--json --all` prints everything.
- Progress lines appear only in a terminal, so that `2>&1` does not mix them into the JSON.
- The agent skill: search for the whole product before its parts, run plain commands, install by the confirmed name. It now
  also starts before small changes that add a general ability (retry, caching, dates); the old text was ignored there.

### Fixed
- An unexpected error in the judge or in the package check no longer loses the candidate list; the result is incomplete and
  says why.
- Downloads of Rust crates were shown as monthly, but ecosyste.ms counts them in total.
- The hourly quota of ecosyste.ms is shared by all anonymous users and was often used up. Its facts now stay on disk for a
  week; when it is used up, older ones are used, nothing more is asked until it is renewed, one note says so, and downloads
  come from npm and pypistats.org.

## [0.5.0] - 2026-12-17

### Added
- The quotes behind a verdict: every judged candidate has `evidence` in the JSON (condition, state, quote and whether it
  stands in the README, the description, the homepage or a list, or is GitHub data); the table shows it for the first one.

### Changed
- The order behind a verdict counts proof and use. Among tools that do the job, those with fewer open conditions come
  first; among tools that fit, those that nobody seems to use or maintain come last, and up to three well-used tools with a
  single open condition stand before them (the verdict is then "verify" and names the unused ones). On 40 opened questions
  the right tool is now first 29 times instead of 27. Before, a backup tool with nine stars came before restic.

### Fixed
- The second look missed facts in long READMEs: option lists in code blocks were dropped, and common words of the need
  filled the space before rare ones. The README of lychee, for example, says `--offline` in line 714.

## [0.4.0] - 2026-12-17

### Changed
- The local files (catalogs, curated lists, embeddings) are asked with the model's first query instead of the whole
  sentence. On 125 sentences the right tool is now among the first 5 of a local source 83 times instead of 39.
- A need in another language is scanned with its English job from the spec in deep searches.
- A result is "incomplete" (exit code 3) when the judge gave no verdict or did not see all its candidates.

### Fixed
- When one of the judge's parallel calls failed, its ten candidates stayed unjudged without a word. The call is now made
  once more, and a remaining gap is reported.

## [0.3.0] - 2026-12-17

### Added
- Deep search ends with a verdict: the judge passed its sealed exam and is now on by default
  (`BUILTALREADY_JUDGE=0` turns it off).
- [docs/configuration.md](docs/configuration.md) lists all environment variables; `--help` lists all commands.
- Known vulnerabilities in the latest release of a candidate's package, as a warning and in `advisories`.
- Heavy prerequisites (database server, message broker, Docker, GPU, Java …) that the README clearly states, as a risk
  next to the verdict. On 200 READMEs it warned 12 times, 11 times rightly.

### Changed
- Numbers are written the English way (1,234).
- Wrong usage and broken local files end with exit code 2; exit code 1 only means that no source could be scanned.

### Fixed
- English needs with words like "her" were taken for another language, which made results without a model "incomplete".
- Building the embedding index without its extra ended in a traceback instead of an explanation.
- The exam history recorded the commit of a surrounding repository when the package was installed inside one.
- The example in docs/evaluation.md did not work.

## [0.2.0] - 2026-12-17

First version under the name builtalready.

### Added
- Quick search over GitHub, Hacker News, npm, crates.io, Homebrew and local data files; deep search with a spec, web
  search by two model families and a judge (experimental, `BUILTALREADY_JUDGE=1`).
- `builtalready setup` and `builtalready status` for the local data files; `BUILTALREADY_HOME` moves all of them at once.
- Your own registry of tools you use, try or have rejected ([docs/registry.md](docs/registry.md)).
- Evidence from the homepage and from curated lists for tools with a very short README.
- Risks next to the verdict: no license, archived, only a few days old.
- Documented JSON output; a test keeps the document and the code equal.

### Changed compared to the private prototype
- Everything is in English: commands, options, environment variables, output and data files.
- "use" is given only after the full README was read; if the rest of the README contradicts a condition, the verdict is
  "verify".
- Who needs the tool and where it is used no longer counts as a condition.
- The number of curated lists that mention a tool comes from the local index. Quick searches that used to wait up to 45
  seconds for a remote service now take about 10.

[Unreleased]: https://github.com/AlparslanSemiz/builtalready/compare/v0.46.0...HEAD
[0.46.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.45.0...v0.46.0
[0.45.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.44.0...v0.45.0
[0.44.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.43.0...v0.44.0
[0.43.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.42.0...v0.43.0
[0.42.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.41.0...v0.42.0
[0.41.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.40.0...v0.41.0
[0.40.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.39.0...v0.40.0
[0.39.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.38.0...v0.39.0
[0.38.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.37.0...v0.38.0
[0.37.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.36.0...v0.37.0
[0.36.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.35.0...v0.36.0
[0.35.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.34.0...v0.35.0
[0.34.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.33.0...v0.34.0
[0.33.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.29.0...v0.30.0
[0.29.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.15.1...v0.16.0
[0.15.1]: https://github.com/AlparslanSemiz/builtalready/compare/v0.15.0...v0.15.1
[0.15.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.11.2...v0.12.0
[0.11.2]: https://github.com/AlparslanSemiz/builtalready/compare/v0.11.1...v0.11.2
[0.11.1]: https://github.com/AlparslanSemiz/builtalready/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.9.2...v0.10.0
[0.9.2]: https://github.com/AlparslanSemiz/builtalready/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/AlparslanSemiz/builtalready/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/AlparslanSemiz/builtalready/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.7.2...v0.8.0
[0.7.2]: https://github.com/AlparslanSemiz/builtalready/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/AlparslanSemiz/builtalready/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/AlparslanSemiz/builtalready/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/AlparslanSemiz/builtalready/releases/tag/v0.2.0
