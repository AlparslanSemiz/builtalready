# Roadmap

What is planned, in order. Finished items move to the [changelog](CHANGELOG.md). Version 1.0 is released only after the
maintainer has reviewed and approved it.

## Next: verdicts you can trust
- [ ] Study every miss of the finished exams and fix the cause, not the case (in progress: needs that are not in English,
      tools whose README does not say what they do *not* need)
- [ ] Measure the effect of the latest changes: full README before "use", homepage and list texts as evidence, context no
      longer counted as a condition
- [ ] Packages: container images (for self-hosted services the image is what you install; only 5 of 25 READMEs name it, so
      another source is needed), Hex and pub.dev
- [ ] More requests for the comparison "agent with and without the skill" (five so far), with the size of the own code as the
      result

- [ ] Quick search for the way agents ask ("open source Calendly alternative, self-hosted"): rare words must count more than
      common ones, and famous but unrelated repositories must not lead (in progress, with a new exam of 64 such needs)
- [ ] A verdict "use" for a tool with one star needs a clear warning

## Ideas from similar tools
Found with builtalready itself on 17 December 2026; all of them are young and have fewer than 50 stars.
- [ ] A local re-ranker for the first candidates when no model is free
      ([RepoRadar](https://github.com/Panther114/RepoRadar) does this after its embedding search)
- [ ] A look for hidden malicious code before something is installed
      ([legwork](https://github.com/kumarganduri/legwork) reports 3 malicious ones among its first 18 repositories)
- [ ] "Contribute" as an answer next to use, part, fork and build, and a package in the Agent Plugins format
      ([github-build-or-reuse](https://github.com/ghspain/github-build-or-reuse))
- [ ] How others use a library, from code search ([fossick](https://github.com/Lipdog/fossick-mcp))

## Works when a model is busy
- [ ] Third model family when Codex and Claude have reached their limits. The Gemini CLI no longer serves personal accounts;
      its successor, the Antigravity CLI, returns structured answers. First prove that its tools can be switched off
- [ ] Better results without any model: other languages, rare words, synonyms (on 45 lesser-known tools the top 10 has the
      right one 7 times without a model and 23 times with one)

## Finds more
- [ ] Cover more small repositories: the fresh catalog has about half of those with 10 to 49 stars
- [ ] More sources: PyPI, Go, Maven, Docker Hub, GitLab, Codeberg, MCP registries, VS Code and JetBrains marketplaces
- [ ] Complete the index of software questions from Stack Exchange
- [ ] Show HN as a source, measured with questions that do not come from Hacker News
- [ ] Weekly news: run it on a schedule, measure four weeks, keep only feeds that contribute
- [ ] Ten new questions a week from real use (`builtalready history`), so that the exam keeps growing

## Easy to set up
- [ ] Download prebuilt data files instead of building them for 30 minutes (after a license check of every source)
- [ ] Smaller data: measure which files and rows are worth their size
- [ ] MCP server, so that agents can search without a shell
- [ ] Configuration file for defaults (language, platform, license rules, own registry)
- [ ] Claude's web search on Linux: verify the bubblewrap sandbox on a real machine
- [ ] Windows: find out what is missing, then support it or say so

## Ready for other people
- [ ] Typed result objects instead of plain dictionaries; a JSON Schema for the output (it has a version field)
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
