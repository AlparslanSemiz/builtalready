# Your own registry

A registry is an optional TOML file that tells builtalready what your project already knows. Point `BUILTALREADY_REGISTRY` to it,
for example in your shell profile or in the project's environment.

```toml
[[tools]]                       # tools you use, try, watch or have rejected
name = "lychee"
url = "https://github.com/lycheeverse/lychee"
status = "in_use"               # in_use, trial, watch or rejected
note = "checks external links in the nightly job"

[[tools]]
name = "markdown-link-check"
url = "https://github.com/tcort/markdown-link-check"
status = "rejected"
note = "needs Node"

[[in_house]]                    # parts you built yourself
name = "release-notes"
queries = ["generate release notes from pull requests", "changelog generator"]
path = "tools/release_notes.py"

[[sources]]                     # extra curated lists, scanned with --area robotics
name = "awesome-robotics"
url = "https://github.com/kiloreux/awesome-robotics"
area = "robotics"
scanner = "awesome"
```

What it changes:

- Matching tools appear above the results, and every candidate shows its status (`in_registry`). A rejected tool keeps its
  reason, so nobody evaluates it twice.
- `builtalready --in-house release-notes` runs the saved queries to see whether something better exists by now.
- `builtalready news` tells you when a new tool matches one of your in-house parts.

A file that breaks the format stops the run with the line (broken TOML) or the field (wrong value) that is wrong.
