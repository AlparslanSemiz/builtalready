# Roadmap

What is planned, in order. Finished items move to the [changelog](CHANGELOG.md). Version 1.0 is released only after the
maintainer has reviewed and approved it.

## Next: verdicts you can trust
- [ ] Study every miss of the finished exams and fix the cause, not the case. Done for exclusions that READMEs do not
      state (sealed set of 20 passed, see `docs/evaluation.md`). Open: the remaining misses of the quick search: say when
      the semantic index is on the disk but its package is missing; let the local channels read every query of the model,
      not only the first; grade the misses that look like defects of the exam blindly with another model
- [ ] Packages: container images (for self-hosted services the image is what you install; only 5 of 25 READMEs name it, so
      another source is needed), Hex and pub.dev
- [ ] Agents that take a library do not always add it to the project's dependency file (3 of 9 runs): measure the new
      sentence of the skill on tasks it was not written for

## Works when a model is busy
- [ ] Better results without any model in other languages than English (the semantic index is English). With a model they are as
      good as in English; without one the search only says that it is weak

## Finds more
- [ ] Forks with 50 or more stars: the catalog leaves every fork out, and 9 of the 30 accepted tools of the exams that no
      local file holds are forks (about 10 MB). Repositories that were renamed after the frozen dump are held under their
      old name (7 of the 30)
- [ ] More sources: PyPI, Go, Maven, Docker Hub, GitLab, Codeberg, MCP registries, VS Code and JetBrains marketplaces
- [ ] Weekly news: it runs every Monday since 21 December 2026 (workflow `news`); after four runs count per feed how many
      of the shown tools only that feed named, and keep only feeds that contribute
- [ ] Ten new questions a week from real use (`builtalready history`), so that the exam keeps growing

## Easy to set up
- [ ] Smaller data (measured, each cut loses none of 500 recorded hits): store the full-text index of both catalogs
      without its own copy of the text (297 MB); drop the 520,000 rows of the fresh catalog without a push in two years
      (130 to 150 MB); keep only the small rows of the repository file after the build (60 MB). Needs its own on/off run
      first: rows under 200 stars without a recent push in catalog and semantic index (260 MB)
- [ ] Configuration file for defaults (language, platform, license rules, own registry)
- [ ] Claude's web search on Linux: verify the bubblewrap sandbox on a real machine
- [ ] Windows: the model command lines are not verified there (nobody is logged in on the test machine); searches without
      a model, `status`, `setup` and `history` run natively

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

## Measured and decided against
- Small repositories without a push in two years, and those with fewer than 10 stars: half a million old rows with 10 to 49
  stars hold none of 929 accepted tools; rows under 10 stars would cost 0.5 to 1.7 GB for at most 5
- Show HN as its own source: none of the 10 tools behind 14 missed questions has a Show HN post; the live Hacker News
  search already includes them
- More of Stack Exchange than the download now brings by itself: the 10,000 questions of an older build named 31 of 929
  accepted tools and decided none of 157 questions
- Judging an exclusion from language statistics, build files or release file names (see `docs/evaluation.md`)

## Ideas, not planned
- Free-text conditions (`must`, `must_not`) in a project file, once there is a way to trust a project file
- Follow a tool you depend on: warn when it is archived, changes its license or gets a better alternative
- Suggest how to combine several found tools for one project
- Share anonymous exam questions between users
