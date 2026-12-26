# Roadmap

What is planned, in order of importance. Finished items are in the [changelog](CHANGELOG.md); ideas that were measured and
not taken are in [docs/decisions.md](docs/decisions.md). A miss in real use is fixed before a miss of an exam.

## Used in every project
- [ ] Agents search before they write. The reminder at the start of a session makes the difference: in twelve trial tasks
      an agent searched in 8 of 9 runs with the skill and the hooks in the project, and in 0 of 9 with the MCP server
      alone. `builtalready init` writes both into a project. Open: a project still needs that command once
- [ ] Know what was really used. The plugin reminds an agent to note its choice (noted in 9 of 9 trial runs, 2 of 9
      before). Open: it works only where the hooks are installed
- [ ] Every week, needs from real use join the exam. So far the right tool was first in 19 of 20

## Results you can trust
- [ ] No copy or namesake of the meant tool among the first ten: counted 9 in 125 searches, none in a top 3
- [ ] A tool and its Homebrew formula are one row in a judged search too (a quick search already joins them)
- [ ] The best known description is shown. Rows below the first 40 sometimes show the text of a list or a question site
      (5.7 % of all rows, none in a first ten); the catalog's GitHub description would replace nearly all of them
- [ ] No gap stays silent and no install name is dead: disabled Homebrew formulae carry no flag in the index, and a
      documentation page that could not be read in a judged search is not named in the result
- [ ] Small known defects, none seen in real use: of two packages with one name in npm and crates.io, both without a
      repository, only the first is listed; a child process that starts in the same instant as a stop signal can
      survive; Ctrl-\ leaves child processes running; an uncompressed catalog answer
      that is cut exactly at a line end replaces the stored file; a truncated part of the semantic index stops its build
      instead of being fetched again; "no telemetry and no tracking" stays unknown for "no tracking" (the safe side)

## Finds more
- [ ] Tools on GitLab and other forges: looked up by name, if an exam shows that they are missed
- [ ] Weekly news: keep only the feeds that name tools no other feed names

## Easy to set up
- [ ] Claude's web search on Linux: distributions ship a bubblewrap older than the needed 0.12, Ubuntu 24.04 blocks
      unprivileged user namespaces by default, and the sandbox hides the login of the `claude` program
- [ ] Windows: try the Antigravity CLI there; tests of signals and process groups are skipped there

## Open to other people
- [ ] A license, and a check of the licenses of all bundled lists
- [ ] On PyPI. The release workflow has the job; it is off until the repository variable `PYPI` is `true`. In this order:
      public repository, data release, green CI, publisher registered on PyPI, first upload. Only then may a text say
      `uvx builtalready`: until then anybody can take the name
- [ ] A short recording
- [ ] Three people who are not the author use it for two weeks

## 1.0: stable
The maintainer decides, together with these results.
- [ ] Commands, flags, JSON output and file locations are stable
- [ ] The sealed exams pass: conditions, "no such tool" questions, lesser-known tools, quick search
- [ ] Two real projects have used it for a month
- [ ] No known bug that gives a wrong `use` verdict
- [ ] A new user gets a useful answer within five minutes

## Ideas, not planned
- Free-text conditions (`must`, `must_not`) in a project file, once there is a way to trust a project file
- Follow a tool you depend on: warn when it is archived, changes its license or gets a better alternative
- Use from Python code: today a few switches hold for the whole process (see "Switches" in docs/architecture.md), so two
  searches in one process would share them
- Suggest how to combine several found tools for one project
- Share anonymous exam questions between users
