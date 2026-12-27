# Data sources and licenses

builtalready reads public interfaces without keys and respects their limits. It does not scrape sites that forbid it.

| Source | Used for | Terms |
|---|---|---|
| GitHub REST and GraphQL | search, metrics, READMEs | GitHub terms; your own rate limit |
| Hacker News (Algolia) | tools and discussions | public API |
| npm, crates.io | packages | public APIs |
| Homebrew | formulae, casks, install counts | BSD-2-Clause |
| OSSInsight dump on Hugging Face (frozen on 22 October 2026) | both local catalogs | ODC-BY: "OSSInsight (PingCAP)" |
| ClickHouse public data set | fresh catalog | GitHub metadata; a demo service that names no license for the data |
| Curated lists (awesome and others) | hub index | per list, see `src/builtalready/data/hubs.toml` |
| awesome.ecosyste.ms, packages.ecosyste.ms | choice of lists, package metrics | CC BY-SA 4.0 |
| Stack Exchange (Software Recommendations) | questions and recommended tools | CC BY-SA 4.0 |
| tldr-pages | short descriptions | CC BY 4.0 |
| Debian package descriptions | long descriptions | per package |
| deps.dev | OpenSSF Scorecard; latest version of a package, its known vulnerabilities and its (signed) source repository | CC BY 4.0 |
| Packagist | repository of a PHP package | public metadata |
| hex.pm, pub.dev | repository, latest release and its state (retired, discontinued) of an Elixir, Erlang or Dart package | public APIs |
| ghcr.io (also for lscr.io, linuxserver's alias), Docker Hub, quay.io | whether a container image exists (ghcr.io: an anonymous pull token and the first tag; Docker Hub: its last update); public addresses only, no redirect to another host | public registry APIs |
| GitHub Trending RSS mirror (mshibanami), Show HN, Console.dev, selfh.st, This Week in Rust | feeds of `builtalready news` | public feeds |
| npm, pypistats.org, crates.io and pub.dev download counts | downloads of the last month, when ecosyste.ms has none for the package | public statistics |

## Addresses

Every address in the code, when it is asked, and what is sent. A test compares this table with the code. Not in it: the
curated lists (`src/builtalready/data/hubs.toml`), sites of candidates that a deep search reads, and what `gh`, the model
programs and DuckDB (its extension site, only in `build-repositories`) contact themselves.

| Address | When | What is sent |
|---|---|---|
| `api.github.com`, `github.com` | search, `setup`, `news` | search terms, repository names; downloads of public files |
| `hn.algolia.com` | search, `news` | search terms |
| `registry.npmjs.org`, `crates.io`, `pypi.org` | search | search terms, package names |
| `api.npmjs.org`, `pypistats.org`, `crates.io`, `pub.dev`, `hex.pm`, `repo.packagist.org` | search | package names |
| `api.deps.dev`, `deps.dev` | search | names of repositories and packages |
| `ecosyste.ms`, `packages.ecosyste.ms`, `awesome.ecosyste.ms` | search, `setup` | names of repositories and packages |
| `ghcr.io`, `hub.docker.com`, `quay.io` | search | names of container images |
| `formulae.brew.sh` | search | nothing: the whole index is downloaded |
| `huggingface.co` | `build-repositories`; `setup --embeddings` (the language model, once) | nothing: public files |
| `raw.githubusercontent.com`, `landscape.cncf.io` | `setup` (`build-hubs`) | nothing: public lists |
| `play.clickhouse.com` | `setup` (`build-fresh-catalog`) | a fixed query |
| `api.stackexchange.com` | `setup` (`build-hubs`) | nothing about you: public questions |
| `deb.debian.org` | `setup` (`build-needs`) | nothing about you: public descriptions |
| `mshibanami.github.io`, `console.dev`, `selfh.st`, `this-week-in-rust.org` | `news` | nothing: public feeds |

## What is redistributed

Two files in the data release; `setup` downloads them and checks their SHA-256. `embeddings-en.tar.gz` holds vectors of the
787,554 repositories with at least 50 stars, made from the other file with
[bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) (MIT). `repositories.tsv.gz` has 1.3 million rows filtered from the
[OSSInsight dump](https://huggingface.co/datasets/ossinsight/github-repos) (credit: "OSSInsight (PingCAP)",
[ODC-BY 1.0](https://opendatacommons.org/licenses/by/1-0/)): id, name, description, topics, stars, license, language, last push
and whether it is archived. The license covers the compilation; names and descriptions belong to the owners of the
repositories. `builtalready build-repositories` makes the same file from the source. If you want a repository of yours removed,
open an issue.

All other local files are built on your machine and are not redistributed: their sources have no clear license for that or a
different one per list.

## What the fresh catalog holds

`fresh-catalog.db` holds the repositories that `catalog.db` lacks: those with at least 10 stars in the ClickHouse data set
(its latest snapshot of each repository) and the small rows of `repositories.tsv.gz`. Both parts follow the same rule: a
repository with fewer than 50 stars is kept only if it was pushed on or after 22 October 2024 (two years before the dump
froze). Forks are left out. So a tool with fewer than 50 stars and no push since that day is not found locally; the GitHub
search can still find it.

Two details of that rule:

- The small rows of the dump also need a description; the rows from ClickHouse do not.
- The snapshot in ClickHouse can be older than the dump. A small repository whose old snapshot shows no recent push, but
  which was pushed later, comes from the dump instead: with the dump's newer numbers, and only if it has a description
  there and `repositories.tsv.gz` is on the machine. `builtalready setup` downloads that file when it builds `catalog.db`;
  if the file was removed afterwards, the fresh catalog is built without the rows of the dump.
