# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
versions follow [Semantic Versioning](https://semver.org/). Before 1.0, minor versions may break things.

## [Unreleased]

### Added
- Known vulnerabilities in the latest release of a candidate's package, as a warning and in `advisories`.
- Heavy prerequisites (database server, message broker, Docker, GPU, Java …) that the README clearly states, as a risk
  next to the verdict. On 200 READMEs it warned 12 times, 11 times rightly.

### Changed
- Numbers are written the English way (1,234).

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

[Unreleased]: https://github.com/AlparslanSemiz/builtalready/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/AlparslanSemiz/builtalready/releases/tag/v0.2.0
