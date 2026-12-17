# Roadmap

What is planned, in order. Finished items move to the [changelog](CHANGELOG.md). Version 1.0 is released only after the
maintainer has reviewed and approved it.

## 0.3: verdicts you can trust
- [ ] Run the sealed exam with conditions; if it passes, `--deep` gives a verdict without `BUILTALREADY_JUDGE=1`
- [ ] Measure the effect of the latest changes: full README before "use", homepage and list texts as evidence, context no
      longer counted as a condition
- [ ] Study every miss of the finished exams and fix the cause, not the case
- [ ] Show heavy prerequisites (database, GPU, cloud account) as a risk next to the verdict
- [ ] Show known vulnerabilities (OSV) as a risk
- [ ] Check that a package really belongs to the repository it names, so that a look-alike package cannot borrow its stars
- [ ] Say where each piece of evidence came from (README, homepage, list, GitHub field)

## 0.4: works when a model is busy
- [ ] Third model family (Gemini CLI) when Codex and Claude have reached their limits
- [ ] Better results without any model: other languages, rare words, synonyms (on 45 lesser-known tools the top 10 has the
      right one 7 times without a model and 23 times with one)
- [ ] Say early that limits are reached instead of after the search

## 0.5: finds more
- [ ] More sources: PyPI, Go, Maven, Docker Hub, GitLab, Codeberg, MCP registries, VS Code and JetBrains marketplaces
- [ ] Complete the index of software questions from Stack Exchange
- [ ] Show HN as a source, measured with questions that do not come from Hacker News
- [ ] Weekly news: run it on a schedule, measure four weeks, keep only feeds that contribute
- [ ] Ten new questions a week from real use, so that the exam keeps growing

## 0.6: easy to set up
- [ ] Download prebuilt data files instead of building them for 30 minutes (after a license check of every source)
- [ ] Smaller data: measure which files and rows are worth their size
- [ ] One command that installs the agent skill for Claude Code, Codex and other agents
- [ ] MCP server, so that agents can search without a shell
- [ ] Configuration file for defaults (language, platform, license rules, own registry)
- [ ] Claude's web search on Linux: verify the bubblewrap sandbox on a real machine
- [ ] Windows: find out what is missing, then support it or say so

## 0.7: ready for other people
- [ ] Typed result objects instead of plain dictionaries; JSON Schema for the output, with a version field
- [ ] Deprecation policy for commands, flags and JSON fields
- [ ] Choose a license; check names, trademarks and the licenses of all bundled lists
- [ ] Publish on PyPI with trusted publishing; signed releases
- [ ] Issue templates, a short video or recording, a comparison with similar tools
- [ ] At least three people who are not the author use it for two weeks

## 1.0: stable
The maintainer decides together with the results below; no version is called 1.0 before that.
- [ ] Commands, flags, JSON output and file locations are stable
- [ ] The sealed exams pass: conditions, "no such tool" questions, lesser-known tools, quick search
- [ ] Two real projects have used it for a month; we know how often a found tool was really used
- [ ] No known bug that gives a wrong "use" verdict
- [ ] A new user gets a useful answer within five minutes

## Ideas, not planned
- Follow a tool you depend on: warn when it is archived, changes its license or gets a better alternative
- Suggest how to combine several found tools for one project
- Share anonymous exam questions between users
