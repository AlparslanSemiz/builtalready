# Data sources and licenses

builtalready reads public interfaces without keys and respects their limits. It does not scrape sites that forbid it.

| Source | Used for | Terms |
|---|---|---|
| GitHub REST and GraphQL | search, metrics, READMEs | GitHub terms; your own rate limit |
| Hacker News (Algolia) | tools and discussions | public API |
| npm, crates.io | packages | public APIs |
| Homebrew | formulae, casks, install counts | BSD-2-Clause |
| OSSInsight dump on Hugging Face | local catalog | ODC-BY: "OSSInsight (PingCAP)" |
| ClickHouse public data set | fresh catalog | GitHub metadata, demo service |
| Curated lists (awesome and others) | hub index | per list, see `src/builtalready/data/hubs.toml` |
| awesome.ecosyste.ms, packages.ecosyste.ms | choice of lists, package metrics | CC BY-SA 4.0 |
| Stack Exchange (Software Recommendations) | questions and recommended tools | CC BY-SA 4.0 |
| tldr-pages | short descriptions | CC BY 4.0 |
| Debian package descriptions | long descriptions | per package |
| deps.dev | OpenSSF Scorecard; latest version of a package, its known vulnerabilities and its (signed) source repository | CC BY 4.0 |
| Packagist | repository of a PHP package | public metadata |
| npm and pypistats.org download counts | downloads of the last month, when ecosyste.ms has none for the package | public statistics |

The local files are built on your machine and are not redistributed. Offering prebuilt files is on the
[roadmap](../ROADMAP.md) and needs a license check for each source first.
