# Architecture

builtalready is a Python package with a command line. Every run is a process of its own: it reads some local SQLite
files, asks a few public services, and prints a result. The MCP server starts the same command for each search.

## Layers

Imports only point downwards. `lint-imports` enforces this in CI.

```mermaid
flowchart TD
    cli["<b>cli</b><br>commands, options, setup, status, local history, MCP server"]
    eval["<b>eval</b><br>exams and statistics"]
    builders["<b>builders</b><br>build the local data files"]
    news["<b>news</b><br>weekly scan for new tools"]
    search["<b>search</b><br>the pipeline, channels and slots, own registry"]
    llm["<b>llm</b><br>model families, query expansion, spec, web search, judge"]
    sources["<b>sources</b><br>GitHub, registries, catalog, hub index, enrichment"]
    infra["<b>infra</b><br>network, processes, sandbox, cache, paths, schemas"]
    core["<b>core</b><br>pure rules: rows, ranking, conditions, evidence, verdict, output"]
    cli --> eval & builders & news
    eval & builders & news --> search --> llm --> sources --> infra --> core
```

`core` contains every decision (what counts as a match, how candidates are ranked, when a condition is proven) and has no
network, files, processes or clock. That makes the rules fast to test and easy to read in one place.

## Where to change what

Start with `search/pipeline.py`: it is the list of steps of a search. The two structures that every step reads and fills are
`core/candidate.py` (one tool) and `core/result.py` (the whole answer); both explain every field. What failed is typed in
`core/failures.py`: a source, a query to it, or a side note that makes no result incomplete. From there:

| You want to change | Look in |
|---|---|
| how conditions such as "without Docker" are read from a need | the prompt in `llm/need_spec.py`; `core/need` only detects that a need states a condition |
| which words count as proof of a condition (a synonym, a negation) | `core/judgment`, from `evidence.py` |
| which candidates are listed, and in which order | `core/selection`, `search`; little use: `core/selection/use_order.py`, warnings: `core/quality.py` |
| when a condition counts as proven, and the verdict | `core/judgment` |
| which package or container image installs a tool | `core/install`; the reads in `sources/registries` |
| the table, the terminal list or the JSON | `core/view`; fields in `core/output_types.py` and `data/schemas` |
| what is read from GitHub, and how often | `sources/github`; the quota in `infra/github_quota.py` |
| the local catalogs | `builders` writes them, `sources/local` reads them |
| what a model is asked | `llm`; the prompts are part of cache keys and measured, see [evaluation.md](evaluation.md) |
| a command or an option | `cli` |
| the skill, the hooks and the reminder for agents | `skills`, `hooks`, `core/agent` |
| curated lists, the dictionary and the sandbox version | `data/*.toml` |

### Adding an option to a search

Take `--starred` as the example:

1. the option: `cli/options.py`, which imports nothing of the search, so that `--help` is quick; a check of its value:
   `cli/checks.py`;
2. a field of `SearchOptions` in `search/one_query.py`, filled in `cli/find.py`; every query of the search then has it;
3. what it does: in `one_query.py` if it changes what is read. If it hides tools, see below;
4. the option in the README, a changelog line, and `cli/mcp_server.py` if agents need it.

An option that **hides tools** by a measure (at most so many stars, say) cannot filter once: measures are renewed on the way, and
some rows come late. Filter `result["candidates"]` in `search/pipeline.py`

- before a model is asked, and only with today's measures (a row from a catalog can have old ones): in `_judge` after
  `enrich.refresh`; in `_check_relevance` before `relevance.sort`, after an `enrich.refresh` of the names in `relevance.pool`;
- before `_score_and_order`: only the first rows get a Scorecard and package names, and hidden rows would use up those places;
- after `_score_and_order`: it reads rows that moved up live, so their measures may have changed.

Two other places name tools: `_list_made_up_names` would list a hidden one as unverified (add its name to `known`), and the web
finds in `result["web"]["candidates"]` have no measures, so filter them by the names of the hidden rows.

### Adding a command or an output format

A **command** is a function that takes its arguments: a line in `COMMANDS` of `__main__.py` and one in the help text of
`cli/options.py`. Its parser is `infra/command_line.Parser`. Failures end with `errors.stop` (exit code 2). Its place in the documents is the README.

An **output format** is a function in `core/view` that turns a finished `Result` into text, without network or clock:

1. the option in `cli/options.py`, in the group of `--json` and `--table`, which exclude each other;
2. the choice in `cli/find.py _print`. The exit codes stay the same, and the reasons of an incomplete result
   (`result.reasons_of`) and what each failed source said (`render.unavailable`) must be in the output, or a reader takes
   "could not look" for "none";
3. cleaning: every text from outside goes through `core/safe_text.py`, with what is special in the new format;
4. `--all` (every candidate) and `--in-house` (several results in one output) work in it too;
5. tests in `tests/core/view`, the README and a changelog line. `tests/cli/test_output_choice.py` runs every option of the
   group with a hostile and incomplete result.

### Adding a warning about a tool

1. The rule: a line of `checks` in `core/quality.py quality_notes`. The terminal, the table and the JSON then show it. If it needs
   a new fact from GitHub, take [these steps](json-output.md#adding-a-field-to-the-output) first.
2. Its text in the list of warnings of `docs/json-output.md`, and a changelog line.
3. Each warning costs points, so it changes the order: measure before and after, see [evaluation.md](evaluation.md).

### Adding a model provider

1. An adapter like `llm/gemini_cli.py` (the shortest one): it starts the provider's own CLI in an empty directory with a minimal
   environment and gives the answer or a reason. `llm/failures.py` holds the words of a reason that decide what happens next.
2. Its question function in `calls.asker`; its CLI in `routing.BINARIES`; in `routes.ROUTES` the variables with which a company
   sends it through a route of its own, so that no need goes past that route (empty if it has none).
3. Where it stands: `routing.FAMILIES` (suggestions, quick web search) and `routing.JUDGE`. The judge prefers a family that did
   not search. Only if it can search the web safely: `web_search.ASKERS`.
4. How it says that a usage limit is reached: a message in `tests/llm/test_limits.py`, and `llm/limits.py` if it is not read.
5. The documents: [configuration.md](configuration.md), and `SECURITY.md` for what is sent to it.

### Adding a place beside GitHub

Finding tools on GitLab, for example, is not one more source: a name `owner/name` means GitHub everywhere (`candidate_rows.is_repo`
decides it), and such a row is read there. The row needs its forge first, then a reader of its measures next to `sources/enrich.py`.
Please open an issue before you start; [ROADMAP.md](../ROADMAP.md) says when it is worth it.

### Adding a source that is searched

1. Its entry in `data/sources.toml`. An awesome list needs nothing else: `scanner = "awesome"`.
2. A package registry: a record in `PACKAGE_SEARCHES` of `sources/remote_search.py`, by the name of its `scanner`, and the
   function that turns one item into a row in `core/texts/package_records.py`. Anything else: a function in
   `sources/remote_search.py` and its line in `search/one_query.py search_source`. A failure raises `Unavailable`; an answer in
   another shape is a failure too (`net.read_list`).
3. The tests: the source in `SOURCES` of `tests/conftest.py` and one tool that it finds in `tests/fake_web.py` (`FOUND`, `_answer`,
   `NOTHING`), and a piece of its address in `FAILING` of `tests/search/test_source_failures.py`, which lets it fail alone.
4. The documents, as the query goes to a new place: the first row in "What it sends" of `SECURITY.md`, "What leaves your machine"
   in the README, "Addresses" in `docs/data-sources.md`, the diagram below, and a changelog line.

`tests/search/test_source_places.py` fails until these lists and both privacy texts name the source. Then measure whether it
finds what the others miss: [evaluation.md](evaluation.md).

### Adding a package registry

1. Its name: `Manager` in `core/output_types.py` and `data/schemas/output.json`. Take the name that ecosyste.ms and deps.dev use
   (`rubygems`, `packagist`); it goes into their addresses unchanged, and with another one the downloads and dependents are
   missing without an error.
2. Its record in `core/install/registries.py`: install commands, links, project files, how names look, languages, its own
   download counts. `Registry` explains every part; leave out what does not exist there. Set `own_share`, so that its names never
   take a place from another registry.
3. Only if deps.dev does not know it: a reader in `sources/registries/registry_records.py`, which says whether the package points
   back to the repository.
4. Only if it finds tools that GitHub does not: searching in it, see "Adding a source that is searched".
5. The documents: "Packages" in `docs/json-output.md`, "Addresses" in `docs/data-sources.md`, and `SECURITY.md` for what is sent
   to it.

`tests/sources/registries/test_registry_places.py` fails until the record is complete or a reason is written down, the example
of an install command is read, and the documents name the registry.

## A quick search

```mermaid
sequenceDiagram
    participant U as you or an agent
    participant P as search.pipeline
    participant M as llm.expansion
    participant S as sources
    U->>P: need
    par
        P->>M: one question: search terms and tool names
        P->>S: GitHub search, Hacker News, npm, crates.io, Homebrew, catalog, need texts
    end
    par
        M->>S: the suggested search terms
        M->>S: suggested names: in the catalogs; an owner/name the frozen catalog lacks is read on GitHub (one batched request per 5 names, at most 2) and must pass the gate
    end
    S->>P: candidates, merged by repository
    P->>S: fresh metrics, downloads, dependents, scorecard
    P->>P: rank, fill the last slots from small-tool channels
    P->>M: which of up to 85 candidates do the job? (name and description only)
    P->>S: package names of the first candidates (manifest, README, then the registry's side) and their container images
    P->>P: inside those that do the job and inside those that do a part, little-used repositories last
    P->>U: list (terminal), table (pipe) or JSON, with everything that was unavailable
```

The order after the check: tools that do the job, then tools that do a part, then the others as they were. Inside each of
the first two groups, neglected tools and repositories that hardly anybody uses stand last. Little use (`use_order.py`)
is a known number of stars under 50 and no other sign: 10,000 downloads a month (3,000 for a crate), 3 dependents, a list, a
Homebrew formula or a need text. Unknown stars are no penalty. This last step runs after the package facts are read, so it
sees the final measures; dead tools keep the place their demotion gave them, and a tool it moves into the first rows gets
their Scorecard, packages and images then.

The small-tool channels are local files: the main catalog without stars, the fresh catalog, the hub index and the semantic
index (if it was built). They start as soon as the model answers and run, at most four scans at a time, while its
queries wait for the network. All of them read the model's first query. With the relevance check on, the keyword channels
also read your own text and the model's other queries: of each of these lists, the first two tools that are not among the
first 25 rows are checked after the others (one that the check reads already is skipped, not replaced); at most 60 rows
come from the channels.

Without a model the semantic index (if it was built) takes part in the ranking instead of the two model questions.

## A deep search adds

1. **Spec.** The same model call also returns the job, conditions (`must`) and exclusions (`must_not`), each marked as
   *stated* by the user or *assumed* by the model. Only stated conditions can eliminate a tool.
2. **Web search** by both model families at the same time. Every tool they name must exist on GitHub or in a registry.
3. **Relevance check.** Up to 85 candidates (the first 25, the model's suggestions, the best of the web search and the extra
   channels) are asked about by name and description; at most 30 that help go on.
4. **Judge.** They are shuffled and shown with their README, without stars or rank, 12 per call. For every condition the model
   must quote the candidate's own text. Code checks that the quote exists, that it talks about the condition and that it is not
   negated; GitHub fields (license, topics, language) are checked directly. Topics are weaker than the judge: they prove
   nothing that it called violated, even if its quote was rejected. If the judge reports a violation that the code cannot
   confirm, the tool is not eliminated, but it cannot get `use` either.
5. **Second look.** Open conditions and the first candidates that fit are checked again with the full README and the
   documentation (the first page in the repository, else the site that the README links to and the homepage). Well-used tools come first: their READMEs
   often leave the features to the documentation.
6. **Verdict**, computed from the proven conditions: `use`, `verify`, `partial`, `no-strong-candidate`, `inconclusive`.

## Switches

A search is one process, so a few modules keep a switch or a counter for the whole run. They are off until somebody sets them;
tests set them with `monkeypatch` (see [testing.md](testing.md)).

| Where | Set by | Holds for | What it changes |
|---|---|---|---|
| `disk_cache.RUN` | `run_scope` in the pipeline | one search | the same request goes out once |
| `disk_cache.STATE` | the exam (`--cache`) | the exam | GitHub answers come from disk, batched reads are off |
| `github_batch.PERSISTENT`, `ecosystems.STORE`, `image_registries.STORE` | `cli.find` | the process | answers are kept on disk; batched reads and the image step are on |
| `github_quota.BUDGET` | `cli.find` | the process | how long a search may wait for GitHub in total |
| `github_quota.SEARCH`, `ecosystems.QUOTA`, `github_allowance.STATE` | the servers' answers | until the quota resets | whether a call waits, is skipped or is saved |
| `search_budget.WITH_MODEL`, `SUB`, `RECORD` | the pipeline | one search | how many GitHub searches each query gets |
| `config` (`ignored`) | the exam | the exam | no configuration files, so a result does not depend on a person |
| `limits.FULL` | a limit that could not be written to disk | until its end | that model family is skipped |
| `process.SHUTDOWN` | a stop signal | the process | no new child process starts |
| `process_tree.WAIT` | the MCP server | the process | children get longer to close (POSIX) |
| `progress.PROGRESS`, `SEEN`, `COUNTS` | `cli.find` (`progress.shown`), at a terminal | the search | progress lines are printed, and a pulse every 8 s |
| `errors.AS_JSON` | `__main__`, with `--json` | the process | an error is printed as JSON on standard output too |
| `homebrew._brew_index`, `remote_search.stars_of` and `dictionary` | the first call | the process | the index, your stars and the dictionary are read once |

## The way of one GitHub read

`remote_search.read_github` is the entry for the rest of the code. Each step answers itself or asks the next one:

1. `disk_cache.once`: the same request goes out once per run (`github_batch.prefetch` puts many answers there with one request);
2. `github_batch.persistent`: measures and READMEs of the last days, on disk;
3. `disk_cache.github`: every answer on disk, only while an exam is replayed;
4. `net.github`: the search quota, and a second try after a refusal;
5. `net._github`: `gh`, or a keyless HTTPS request without it.

## Principles

- **Nothing is made up.** Unknown values stay `?`. A failed source is named in the result, and so is an answer in
  another shape: "could not look" is never "none". If GitHub's search or a model query failed, the result is incomplete
  (exit code 3); if no source answered, the exit code is 1.
- **The model proposes, code decides.** Names are verified, quotes are checked, verdicts are computed.
- **Budgets everywhere.** GitHub searches per need, time per model call, size per download, rows per file, and waits
  for GitHub's search quota (30 calls a minute per login, shared with every other process on it): a search waits at
  most 65 s in total (`infra/github_quota.py`). After the first wait that does not fit, nothing waits: a search call
  that would wait fails at once without a request, a repository or README read is sent but not retried after a quota
  error, and the result is incomplete with one reason, whichever read met it. Builders, the news scan and exams wait as
  long as the quota needs. A call that finds the quota taken by another process reads the reset time and waits for it once, together with
  the other calls of its run.
- **Cheap first.** Local files before the network, one batched request before many small ones, cache before both.
- **Two families.** Every model step works with Codex or Claude; if one is at its limit the other one answers. The judge is
  preferably not the family that searched.

## Local files

`builtalready status` shows them; `infra/paths.py` defines them. A failed or interrupted build leaves the old file in use, and
only one build of a file runs at a time (`infra/build_lock.py`, the empty `.<file>.lock` next to it).

| File | Content | Built by |
|---|---|---|
| `catalog.db` | GitHub repositories with 50 or more stars, full-text index | `build-catalog` |
| `fresh-catalog.db` | newer and smaller repositories | `build-fresh-catalog` |
| `hubs.db` | entries of curated lists and other hubs, with the number of independent lists per tool | `build-hubs` |
| `needs.db` | how other people describe the tools (lists, tldr pages, Debian) | `build-needs` |
| `embeddings-en/` | optional vectors: more candidates in quick and deep searches, the ranking without a model | `build-embeddings` |
| `cache/` | answers of GitHub, models, web searches and Homebrew | every run |
