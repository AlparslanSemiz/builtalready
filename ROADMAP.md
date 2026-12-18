# Roadmap

What is planned, in order. Finished items move to the [changelog](CHANGELOG.md). Version 1.0 is released only after the
maintainer has reviewed and approved it.

## Next: verdicts you can trust
- [ ] Study every miss of the finished exams and fix the cause, not the case (in progress: tools whose README does not say
      what they do *not* need)
- [ ] Packages: container images (for self-hosted services the image is what you install; only 5 of 25 READMEs name it, so
      another source is needed), Hex and pub.dev
- [ ] Agents that take a library do not always add it to the project's dependency file (3 of 9 runs): measure the new
      sentence of the skill on tasks it was not written for

## Works when a model is busy
- [ ] Better results without any model in other languages than English (the semantic index is English). With a model they are as
      good as in English; without one the search only says that it is weak

## Finds more
- [ ] Small repositories without a push in two years, and those with fewer than 10 stars: worth their size?
- [ ] More sources: PyPI, Go, Maven, Docker Hub, GitLab, Codeberg, MCP registries, VS Code and JetBrains marketplaces
- [ ] Complete the index of software questions from Stack Exchange
- [ ] Show HN as a source, measured with questions that do not come from Hacker News
- [ ] Weekly news: it runs every Monday since 21 December 2026 (workflow `news`); after four runs count per feed how many
      of the shown tools only that feed named, and keep only feeds that contribute
- [ ] Ten new questions a week from real use (`builtalready history`), so that the exam keeps growing

## Easy to set up
- [ ] Smaller data: measure which files and rows are worth their size
- [ ] Configuration file for defaults (language, platform, license rules, own registry)
- [ ] Claude's web search on Linux: verify the bubblewrap sandbox on a real machine
- [ ] Windows: find out what is missing, then support it or say so

## Ready for other people
- [ ] Typed result objects instead of plain dictionaries; a JSON Schema for the output (it has a version field)
- [ ] Choose a license; check names, trademarks and the licenses of all bundled lists
- [ ] Publish on PyPI with trusted publishing; signed releases
- [ ] A short video or recording
- [ ] At least three people who are not the author use it for two weeks

## 1.0: stable
The maintainer decides together with the results below; no version is called 1.0 before that.
- [ ] Commands, flags, JSON output and file locations are stable
- [ ] The sealed exams pass: conditions, "no such tool" questions, lesser-known tools, quick search
- [ ] Two real projects have used it for a month; we know how often a found tool was really used
- [ ] No known bug that gives a wrong "use" verdict
- [ ] A new user gets a useful answer within five minutes

## Ideas, not planned
- Free-text conditions (`must`, `must_not`) in a project file, once there is a way to trust a project file
- Follow a tool you depend on: warn when it is archived, changes its license or gets a better alternative
- Suggest how to combine several found tools for one project
- Share anonymous exam questions between users
