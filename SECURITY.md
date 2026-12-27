# Security

## Report a problem

Please report vulnerabilities privately through GitHub ("Security" tab, "Report a vulnerability"), not in a public issue.
Only the latest version gets fixes; [what was wrong in earlier ones](#known-problems-of-earlier-versions) stands at the end.

## Install the checked file

The files of a release are built by the public workflow `release.yml`. From 0.13.0 on you can check that:
`gh attestation verify <file> --repo AlparslanSemiz/builtalready`. The options below also bind the version and the workflow; exit
code 0 means verified, a pipe prints nothing. An installation from the git address, as in the README,
builds from the source of the tag and is not covered by that proof. To install the checked file (`&&` stops at the first command that fails):

```sh
gh release download v0.46.0 --repo AlparslanSemiz/builtalready --pattern "*.whl" --pattern constraints.txt &&
gh attestation verify builtalready-0.46.0-py3-none-any.whl --repo AlparslanSemiz/builtalready --source-ref refs/tags/v0.46.0 --signer-workflow AlparslanSemiz/builtalready/.github/workflows/release.yml &&
gh attestation verify constraints.txt --repo AlparslanSemiz/builtalready --source-ref refs/tags/v0.46.0 --signer-workflow AlparslanSemiz/builtalready/.github/workflows/release.yml &&
uv tool install --constraints constraints.txt ./builtalready-0.46.0-py3-none-any.whl
```

With the hash of every dependency checked too, in an environment of its own:

```sh
gh release download v0.46.0 --repo AlparslanSemiz/builtalready --pattern "*.whl" --pattern requirements.txt &&
gh attestation verify builtalready-0.46.0-py3-none-any.whl --repo AlparslanSemiz/builtalready --source-ref refs/tags/v0.46.0 --signer-workflow AlparslanSemiz/builtalready/.github/workflows/release.yml &&
gh attestation verify requirements.txt --repo AlparslanSemiz/builtalready --source-ref refs/tags/v0.46.0 --signer-workflow AlparslanSemiz/builtalready/.github/workflows/release.yml &&
uv venv builtalready-env &&
uv pip install -p builtalready-env --require-hashes -r requirements.txt &&
uv pip install -p builtalready-env --no-deps ./builtalready-0.46.0-py3-none-any.whl
```

`requirements.txt` holds the versions of the 7 packages of the command alone with their hashes, `requirements-all.txt` those with
all extras (from 0.26.0 on), for `pip install --require-hashes -r requirements.txt`
before the wheel (`pip install --no-deps` with the wheel's name). `constraints.txt` (from 0.20.0 on) names the dependency versions that the checks of the release ran with. It fixes versions, not
hashes. Without it you get the newest versions that `pyproject.toml` allows.

builtalready is not on PyPI or npm yet. A package with this name there is not ours.

The Claude Code plugin installs the files of the last release tag. `npx skills add` follows the main branch, not a release.
To hold one reviewed version of both, clone its tag and add that folder: `/plugin marketplace add ./builtalready`.

## What a result does not say

A candidate is not checked for malware. "Confirmed" means that the repository and the package belong together; a hostile
project can confirm its own package. An unsigned package that was first published less than 90 days ago gets a
warning, and none is confirmed if the repository was then already more than 180 days old. How strong the proof is depends on
`signed` and `confirmed_by`: `attestation` is a signed origin; `manifest`
and `readme` mean that the repository names the package and the package names the repository, and anybody can publish a name
that is still free; `established` means that a much used package has had the project's own name for years. So a command to copy (`start_here.install`, `builtalready check`) is only shown for a signed package (if it is
less than 90 days old, only if the project is older and has 100 stars, or has 20,000 downloads a month: a hostile repository can sign too), one
that Homebrew checked, or an unsigned one that is not new and that itself has many users (at least 10,000 downloads a month or 100,000 in total, and 20 dependent repositories; such numbers can be
made, so read the name before you run the command). A Go module needs no signature: its path is an address of the repository (or of its former owner, whom GitHub forwards), but the project needs 100 stars or 20,000 downloads a month. If the README warns of copies or says that the
project is not in a registry, only a signed origin counts there, but not every wording is recognized. Look at a tool that hardly anybody uses before you install it.

A release stops if a dependency has a known vulnerability. One exception is written into `release.yml`: CVE-2026-137940 in Pillow, which
only the extra `embeddings` installs. It has no fix yet and needs arithmetic on a crafted image; builtalready opens no images.

## For companies

- Install the checked file (above) instead of the git address.
- `BUILTALREADY_NO_MODEL=1` keeps every need away from the model providers, `BUILTALREADY_RESERVE=0` only from the reserve model
  (Google). More: [configuration](docs/configuration.md).
- The reserve model's program takes the prompt as a command argument, so other programs of the same computer can see it while
  it runs. Codex and Claude get it through standard input. The search words of a GitHub search are arguments of `gh` in the same way.
- `builtalready check owner/name` asks about that repository and its packages only (a name without an owner is asked for at GitHub, npm and PyPI). With `--must` or `--must-not` it does what a deep
  search does with one candidate: the conditions and the repository's texts go to a model, names in the conditions go to GitHub's
  code search under your login, and documentation pages that the README links to are read, also on other sites. So write no internal
  names into conditions. With `--no-model` or `BUILTALREADY_NO_MODEL=1` none of this happens.

## What builtalready does on your machine

- It writes to its cache directory (`builtalready status` shows it), and elsewhere only when you name a file
  (`news --output`, the `--output` of the build commands) or run `builtalready init`, which writes
  `.claude/skills/builtalready/SKILL.md` and `.claude/settings.json` in the project folder. During a model call it also uses
  a temporary folder, which is deleted afterwards.
- It keeps your searches and what you chose in a local file (`builtalready history`); the file is never sent.
  `BUILTALREADY_HISTORY=/dev/null` turns it off. Answers of models and web searches stay in the cache directory and repeat
  the need in part; each is deleted after 30 days, with the next new answer.
- With the plugin, a hook looks whether a search was followed by a choice. It reads the end of the history and, when a
  subagent stops, the calls in that subagent's transcript. Beside the history it notes which searches it asked about, as fingerprints. The history keeps the session id for that. Neither is sent.
- It does not follow a symbolic link where it reads or writes its cache and history files (`O_NOFOLLOW`). Windows has no
  such flag: there a link that exists when the file is opened is refused, but one put in place in the instant between
  that check and the opening would be followed.
- It starts `gh`, `codex`, `claude`, `agy` (Antigravity), for the sandbox `sandbox-exec` (macOS), on Windows `taskkill`,
  and itself in a second process (the semantic index, a search over MCP); always with an argument list,
  never through a shell (on Windows a `.cmd` file runs in `cmd.exe` and only gets arguments that it cannot read as commands).
- It downloads data and parses it. It runs no downloaded code, with one exception: `build-repositories`, which `setup` never
  calls, lets DuckDB download and load its extension `httpfs` (from extensions.duckdb.org).

## What it sends

| To | What |
|---|---|
| GitHub, Hacker News, npm, crates.io | the query or search terms made from it; a deep search and `check` with conditions ask GitHub also for names in your conditions, those of your configuration file included |
| GitHub, ecosyste.ms, deps.dev, npm, pypi.org, pypistats.org, crates.io, Packagist, hex.pm, pub.dev | names of candidate repositories and packages |
| ghcr.io (also for lscr.io images), Docker Hub (hub.docker.com), quay.io | names of container images: the repository's own name under its owner, and images that a candidate's README or compose file names (only well-formed names on these hosts) |
| the homepage or documentation site of a candidate (deep mode) | a normal page request, respecting robots.txt |
| pages that the model opens in a web search (deep mode) | requests by the model's own CLI or its provider, for addresses that the model chooses |
| OpenAI and Anthropic (often both in one search), through their CLIs, if they are logged in and you do not say `--no-model` | the query, your conditions (options and configuration files) and, for the relevance check and the judge, public texts of candidates |
| Google, through the Antigravity CLI, if it is installed and both others fail | the query and your conditions, never text of candidates |
| the hosts that `setup` downloads from (Homebrew, Hugging Face, Debian and others) | nothing about you; each is in the table named below |

Every address that the code requests is in the table "Addresses" of [docs/data-sources.md](docs/data-sources.md#addresses).

The CLIs of Codex and Claude add to every question what they always add: the working folder (a new empty one below the
temporary folder, whose path on Windows usually has your account name in it), the operating system and the shell.

There is no telemetry, and `gh` is called with its own telemetry off (`GH_TELEMETRY=false`, unless you set it). The user agent
is neutral; GitHub sees your `gh` login. Only `PATH`, `HOME`, `LANG`, `USER`, the
folders `CLAUDE_CONFIG_DIR` and `CODEX_HOME` the proxy variables and your switches against telemetry (`DO_NOT_TRACK`, `DISABLE_TELEMETRY`, `DISABLE_ERROR_REPORTING`,
`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`) are passed to a model CLI, on Windows also `SYSTEMROOT`, `COMSPEC`, `PATHEXT`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP` and
`TMP`. Logins stay in the official CLIs; builtalready never reads or stores a login token. The only token it handles is ghcr.io's
anonymous pull token for a public image: it is kept in memory for the one request that lists the image's tags, and never
stored, logged or cached. Registry requests connect to public addresses only and treat a redirect to another host as an
error, so the token is only ever sent to ghcr.io.

## How model calls are contained

A model is asked with the login of its own CLI, at the provider's default address. If a variable sends your model traffic
elsewhere (`ANTHROPIC_BASE_URL`, Bedrock, Vertex, `OPENAI_BASE_URL`), that model is not asked and the result says so. A gateway
that only your Claude or Codex settings file names is **not** seen, because those files are not read: use `--no-model` then.

Candidate texts are untrusted and may try to instruct the model. Therefore:

- The judge runs in an empty temporary directory and answers in a fixed JSON schema. Claude gets no tools. Codex starts without
  your `config.toml` (`--ignore-user-config`), so your MCP servers, plugins and hooks do not exist for it; a few built-in tools
  cannot be switched off, so an answer is dropped if any tool ran. Codex still adds your global `AGENTS.md`
  (`~/.codex/AGENTS.md`), if you have one, to what it sends to OpenAI.
- **Words that must never leave your computer** belong into `private = ["Acme-Vault"]` in your configuration file: a search or `check` that contains one
  is refused before anything is sent, also to a model ([configuration](docs/configuration.md)). A second check stands where requests and
  prompts leave the program; it stops a single one that contains such a word, whatever step wrote it. Another spelling is another word. The words
  of your user file also count if `BUILTALREADY_CONFIG` names another file or none.
- A name that your need excludes is left out of the searches if it is written as a name ("not Acme-internal", "other than AcmeVault") or belongs
  to a well-known tool. Not every wording is recognized, and "alternative to X" or "instead of X" searches for X: the line "Read as excluded" shows what was. For a name that must not leave your machine
  use `--must-not` with `--no-model`, or leave it out; with a model it goes to the model provider like the rest of the need.
- The model of the optional extra `embeddings` is loaded by the package fastembed from Hugging Face; builtalready does not pin its hash.
- Private repositories that your `gh` login can see are treated as if they did not exist: their texts are not read. A name that a public package or link gave may already have
  been asked for.
  `gh` is always asked about github.com, also if you use a GitHub Enterprise server (`GH_HOST` is ignored).
- Candidate texts are fenced with a random-looking marker derived from the text itself.
- A condition counts as met only if the quoted words really occur in that candidate's own text; the verdict is computed
  by code, not taken from the model.
- The tools of the Antigravity CLI cannot all be switched off (`search_web` ran in spite of its deny rule in a test). It only
  gets your own words, never text from outside, and an answer is dropped if a tool ran.
- Web search is the only step with tools. For Claude it runs inside Seatbelt on macOS: no shell, no home directory
  except the login keychain, HTTPS only. Without a working sandbox Claude gets no web tools. Codex runs read-only with its
  shell switched off.
- Links from READMEs are read over HTTPS from public addresses only, never from your own network, and only if the robots.txt of
  the linked host allows it (a redirect to another host is followed without asking there). Behind a proxy the name must also resolve on your machine, to public addresses only; else the page is not read.
- Text from outside loses its control characters before it is printed; Markdown that can hide or fake something (Markdown links, tables, code) is escaped or removed in the tables and
  lists, but stays in the JSON. The registry of a project that you search in is shown as the project's, not as yours.

## Known problems of earlier versions

- **before 0.39.0:** with `--no-model` and a condition option (`--must`, `--job` …), a name that the need excludes ("not Acme-internal")
  was still sent to GitHub, npm, crates.io and Hacker News, although the output showed it as excluded. Now every search passes one check.
- **before 0.46.0:** `check` with the address or the name of a package could read a well-known repository of the same name and show its command:
  `check npm:react-dom` answered with `npm install @hot-loader/react-dom`. The line that said so was not in the JSON.
- **before 0.45.0:** a tool name that the need excludes in plain small letters ("not zod") stayed in the search words although this page said that the
  name of a well-known tool does not; the output said so. A name written as one ("not AcmeVault") was left out.
- **only 0.44.0:** a command was shown for an unsigned package with a million downloads a month whose dependents nobody had counted. This page asks for both.
- **before 0.44.0:** `BUILTALREADY_NO_MODEL=1` did not stop `check` with conditions from reading documentation pages of other sites, although this
  page said so (`--no-model` did). The conditions themselves were not sent.
- **before 0.43.0:** `BUILTALREADY_CONFIG=/dev/null`, which a line of the output suggests in a project with its own defaults, turned the `private` words of
  the user file off too. And the last check before sending did not read the prompt of the reserve model (Antigravity); the early check did.
- **before 0.42.0:** a `private` word (0.40.0 and 0.41.0) was still sent by `--in-house` if a stored query of your registry has it, and if its letters
  were written in another Unicode form ("Ş" as two characters). Now every address and every prompt is checked right before it is sent.
- **0.40.0 only:** a `private` word was looked for in what you typed, but not in the conditions of your own configuration file, and not if
  a `--spec-json` spelled it with letters outside ASCII ("Şirket"): such a search was sent.
- **0.39.0 only:** on Windows, the `winget`, `scoop` or `choco` command of a README was shown without any proof that the package is the
  project's own, even if the README warned against it.
- **before 0.38.0:** a signed package got an install command even if it was hours old and nobody used it. A signature proves which
  repository built a package, not that the repository is honest.
- **before 0.37.0:** a name that the need excludes was left out of the searches only after a comma or "but" and only with `--no-model`.
  "log viewer not Acme-internal" and "other than AcmeVault" still sent it to GitHub, Hacker News and the package registries.
- **before 0.36.0:** with `--no-model`, a name that the need excludes ("not Acme-internal") was shown as excluded but still sent to
  GitHub and Hacker News as a search word.
- **before 0.35.0:** the package of another project of the same owner could be confirmed for a repository that it was once released from
  (`ultralytics` for ultralytics/yolov5), and a package that its authors deprecated on npm got an install command.
- **before 0.34.0:** `check` did not say that a repository is a fork, although it shows the description and license of the original; and
  a package that a README names as one example of several could be given as the install command.
- **before 0.32.0:** a crate with `publish = false`, or a Python project that PyPI refuses by its classifier, confirmed a stranger's
  package of the same name. No install command was printed for it.
- **before 0.29.0:** the dates and downloads of a stranger's package with the repository's name could be shown as the project's, marked
  only as not confirmed.
- **before 0.31.0:** `check` with conditions put the repository's description into the part of the prompt that is not marked as data.
- **before 0.30.0:** next to a Homebrew command stood the `cargo add` of an unsigned crate without a check of its age and use.
- **before 0.28.0:** an install command for an unsigned package could rest on the downloads of another package of the same
  repository.
- **before 0.24.0:** the project's own manifest confirmed such a copy even if the README warned against it.
- **before 0.23.0:** a README that warned against a copy of its package ("do not use `pip install widget`") could confirm that
  copy as the project's own. 0.22.0 closed this only for a warning in the same sentence.
- **before 0.19.0:** if a public package or link named a private repository that your `gh` login can see, a deep search could
  send its README to the model provider. 0.18.0 closed this except for a repository that was public when a search last read
  it, at most a week earlier, and was made private since.
- **before 0.15.1:** a search over MCP, or with the semantic index, ran the code of a folder `builtalready` in the current
  project.
