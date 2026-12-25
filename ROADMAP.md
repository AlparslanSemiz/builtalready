# Roadmap

What is planned, in order. Finished items move to the [changelog](CHANGELOG.md). Version 1.0 is released only after the
maintainer has reviewed and approved it.

The tool is built for its maintainer's own daily work first: that it is used there, is right and does what is wanted
decides what comes next. Use by other people follows from that and is not a goal of its own, so the items for other
people come last.

## Next: used in our own work every day
- [ ] Every coding session searches before it writes. The reminder at the start of a session is what makes an agent
      search (5 of 5 small tasks with it, 2 of 5 without); it is part of the plugin. The maintainer decided on 20 December 2026 not to
      install the plugin in his agent profiles: a project carries the tool in its own two files instead. Measured on twelve tasks (19 December 2026): the MCP server alone 0 of 9, with a
      line in the project's `CLAUDE.md` 3 of 9, the skill in the project with that line 2 of 9; the skill and the
      plugin's hooks in the project's own `.claude/` 8 of 9 (the plugin: 9 of 9). So one project can carry the tool in two
      files, and `builtalready init` writes them (and updates them after an update of the tool). The maintainer's project
      template runs `builtalready init` on the project root in its setup step when the command is installed,
      and that template is released (22 December 2026). The step is kept only if searches show up in
      `builtalready history` from sessions of the projects it starts; with none after three projects it goes.
      Open: projects that start without the template still need the command once
- [ ] Know what was really used. The first 37 real searches hold no recorded choice; with the plugin, agents recorded
      it in 9 of 28 trial runs, although the skill asks for it. Built: the plugin reminds at the end of a turn that
      searched and noted no choice (a choice noted in 9 of 9 trial runs, 2 of 9 before; in sessions of two turns the note
      came after the decision in 3 of 3), and `chose` takes the package names that a result lists. Open: like the
      reminder at the start, it only works where the plugin is installed or `builtalready init` put the hooks. For a month, real use is also graded by hand
      every week from the history and the agents' own session logs; only a rule that proves right there moves into
      `history`
- [ ] A miss or an annoyance in real use is fixed before a miss of an exam; ten new questions a week from real use
      (`builtalready history`) go into the exam, so that it keeps growing. The first ten (week of 14 December 2026): the
      right tool first in 10 of 10. Fixed from those results: a repository that hardly anybody uses no longer stands
      between used tools of its group, and a search no longer waits without limit for GitHub's quota when other
      searches on the same login use it up (one quick search had taken 39 minutes; now at most 65 s of waiting, then
      an answer that says what is missing). The second ten (searches of 18 to 20 December 2026): the right tool first
      in 9 of 10 and in the top 3 in 10 of 10. The one that was not first is a tool whose repositories have 1 to 4
      stars: the quick search listed a namesake of it at place 6 and another accepted tool at place 2, the deep search
      listed four of its repositories at places 2 to 5. Both causes are counted below (rows under 10 stars, namesakes
      of a name that the model gives), so nothing was changed

## Verdicts you can trust
- [ ] What a list shows is right: no repository among the first ten that is gone, a copy or a namesake of the tool
      that was meant. Counted on stored results: a repository that GitHub no longer has stood in the first ten of 11
      of 140 lists (fixed: it leaves the result when GitHub clearly says that it is gone; 0 in a rerun of those
      lists), 9 namesakes or copies in the top 10 of 125 searches and none in a top 3. The misses of the finished
      exams are studied (15 of 19 were defects of the answer key, see `docs/evaluation.md`), and the next sealed set
      is written and waits for a change that needs it. It could not be built from needs that no model answers by name:
      there were 2 in 128 drafts, so finding a name is rarely what the search adds to a model. One tool shown twice
      (its repository and a Homebrew formula without one) stood in 2 of 1,207 stored first tens and in 2 of 32 real
      searches, each time in a top 3 (fixed: the formula merges only when it is built from the repository's confirmed
      package; 0 in a rerun, 10 pairs merged in 64 searches, all the same tool, no hit lost). Open: a judged search
      (`--deep` unless `BUILTALREADY_JUDGE=0`, any search with `BUILTALREADY_JUDGE=1`) does not join them (0 of 107
      stored deep first tens hold such a pair)
- [ ] Descriptions that the list shows are the best one known. Counted on 20 December 2026 in 39 searches (the fourteen
      of 19 December, fifteen needs about planning a project, `real-use-2026-w51`; 7,308 rows, 7,222 with a
      description). Open: a row that GitHub is not read for (below the first 40 and outside the judge pool) shows the
      text of a list, a collection or a question site instead of the repository's own: 409 rows (5.7 %), none in a first
      ten (the best at place 25), 86 of them the same text as the catalog's GitHub description, some poor (a question,
      "redis/redis Stars ...", a sentence about one part of the repository). The smallest change: for such a row, the
      catalog's GitHub description (402 of the 409 have one) replaces the text of a list, collection or question site.
      Counted with it and too few to change anything: a GitHub description that is only the repository's name replaced a
      better one 7 times in 3,298 rows with a GitHub description (0.2 %), none in a first ten (places 19 and 20 the
      best), and 29 such descriptions were shown, none in a first ten
- [ ] No gap stays silent, and no install name is dead. Open: the Homebrew index holds disabled formulae without a flag,
      so one can be shown as the install name (seen for `icculus/smpeg`); a documentation page that could not be read in
      a judged search is not named in the result
- [ ] Small leftovers of the December bug hunt (each reproduced, none seen in real use): a child process that starts in
      the same instant as a stop signal can survive; Ctrl-\ leaves child processes running; `build-needs` has no
      build lock; an uncompressed catalog answer that is cut exactly at a line end replaces the stored file; a truncated
      part of the semantic index stops its build instead of being fetched again; a quote such as "no telemetry and no
      tracking" stays unknown for "no tracking" (the safe side)

## Finds more
- [ ] Tools that live on another forge or in a marketplace (measured on 36 needs: package registries as search engines add
      nothing; 4 misses where the model named the right tool and a GitHub namesake took its place). Done without any new
      service: an archived or mirror repository says where the project lives, mirrors are labeled, and names of the model
      that no candidate stands for are listed. Open: name lookups on gitlab.com, only if a sealed set shows a gap now
- [ ] Weekly news: it runs every Monday since 21 December 2026 (workflow `news`); after four runs count per feed how many
      of the shown tools only that feed named, and keep only feeds that contribute

## Easy to set up
- [ ] Claude's web search on Linux: the isolation holds on a real kernel (probe in the `platforms` workflow), but three
      things are open: distributions ship bubblewrap older than the 0.12 that the profile asks for; Ubuntu 24.04 blocks
      unprivileged user namespaces until a setting allows them; the `claude` program and its login live in the home
      directory, which the sandbox hides. The last one needs a Linux machine with a logged-in Claude Code
- [ ] Windows: Codex and Claude answered there in quick and deep searches, and the terminal list was run in a Windows
      pseudo terminal (26 December 2026). Open: the Antigravity CLI; the tests of signals and process groups are skipped there

## Ready for other people
Not before the tool has proved itself in our own work.
- [ ] Typed result objects instead of plain dictionaries. Done: a JSON Schema for the output (`builtalready schema`) and
      typed dictionaries for everything that is printed. Open: the candidates inside the search are still plain
      dictionaries (typing them at once gave 455 errors, so it goes module by module)
- [ ] Choose a license; check names, trademarks and the licenses of all bundled lists
- [ ] Before the repository becomes public, check the history from before 17 December 2026 or leave it out: it was
      joined from the tool's earlier private repository (366 commits, written in another language, with names of
      private projects; a scan found no secrets and only no-reply addresses)
- [ ] Publish on PyPI. The release workflow has the job (trusted publishing, off until the repository variable `PYPI` is
      `true`). In this order: the repository is public, the data release is there, CI is green, the publisher is registered on
      PyPI, the first upload is there; only then may a text say `uvx builtalready`, because until then anybody can take the name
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
- Finding the taken tool from the project's dependency files, as a first step: right in 25 of 28 agent trial runs, but in
  the real searches so far it would have shown nothing (most were surveys, and the one take was a command line tool that
  no dependency file names), and worktrees, monorepos and later unrelated additions give wrong answers
- Without a model, searching only with the English words of a need in another language: on the 90 needs it was built
  with, the right tool in the first ten went from 9 to 22; on a sealed set of 30 needs it stayed at 10 (three needs got
  a better place, none a worse one). The gain did not carry over, so the rule and its three modules were not taken
- Better results without a model for a need in another language: needs are searched in English instead (the
  maintainer's decision, 19 December 2026). The sources are English; a need in another language is translated by the
  model and then does as well as in English, and agents ask in English by themselves: with the request in Turkish
  every need was in English in 11 of 11 trial sessions that searched, with and without a sentence in the skill that
  asks for it, so the sentence was not added (and for eight needs about Turkey's own systems the Turkish and the
  English search gave the same first tool in 6, the first two swapped in 2). Also measured on the way: when the
  English semantic index reads the need as written and no model answers, the right tool is in the top 10 for 16 of 80
  German and Spanish needs instead of 9, but for 7 of 40 Turkish needs instead of 9; switched on for every language it
  missed its limit (two needs lost a hit)
- Letting the exam follow renamed repositories: of the 855 repositories that the exams with a run accept, 15 names
  lead to another name on GitHub today and 2 are gone; in the 25 stored runs none of the 67 misses in the top 10 had
  the right tool listed under another name. Following a name would also be wrong: one of the 15 old names now belongs
  to a newer repository of the same owner, and the accepted one lives on under a third name (seen only by its
  repository id)
- Container images that are stated outside the project's own README and root compose file. 23 of 30 services of a
  fresh sample get their image. Of the 7 others, 3 would be found by following the README's links to a sibling
  repository or a compose file (a second round of requests in every search, and a client or plug-in that links the
  server's packaging repository could get the server's image), 1 by reading every compose file of the tree (about ten
  tree reads per search), 3 by nothing safe; the list of Docker Official Images adds none of the 7. An independent
  review gave the design 3 of 10. A result without an image costs one look at the project's install page; a wrong
  image is run
- Asking the model for `owner/name` in a plain quick search, and keeping a bare name that several repositories carry.
  Counted on 125 stored searches with 791 names of the model: 592 were found in the catalogs, 34 of them (5.8 %) as a
  namesake or a copy of the tool that was meant, none of those in the top 3 and 9 in the top 10; no need lost its
  top-3 place through a name (0 of 109). Asked only for `owner/name`, as the deep search does, the model names a
  repository that does not exist in about 1 guess of 5. A name that several repositories carry is dropped when the
  descriptions do not decide (41 names); passing the two most starred on to the relevance check would bring 4 lost
  tools back to places 4 to 10, at the price of a special path through three modules and 51 namesakes for the check to
  refuse. Names that no candidate stands for are listed in the result as before
- More for renamed repositories than the live check of 0.9.0 (a repository that the model names as `owner/name` and
  the frozen catalog lacks is read on GitHub and has to pass a gate). Rows of a renamed repository stand twice in the
  fresh catalog, but in 140 result lists no repository stood twice in the first ten and none under an old name,
  because the live read merges a moved repository with its earlier row. A name that a newer repository took over after
  a rename is read as that newer repository (1 of the 855 accepted tools of the exams); reading by repository id
  instead of by name would need the id on every path
- Leaving rows under 200 stars without a push in two years out of catalog and semantic index (311,221 of 787,554 rows;
  212 MB measured, after the two catalogs had gone from 863 to 481 MB with the same results). The same 100 needs ran
  with the full and with the cut data, with and without a model, limits written before: no need lost a top-10 hit,
  none of the ten needs from real use lost anything, the saving was there, but two needs lost their top-3 place
  without a model (limit: one). Neither lost tool was a cut row: without a model the search terms for GitHub are
  chosen by counts over the catalog's rows, and 34 of 100 needs got other terms. 3 of 1,199 accepted tools of the
  exams are cut rows, and of the 19 cut rows in the first ten of 140 stored lists 12 were noise
- Forks in the catalogs: of 100 forks with 50 or more stars sorted by hand, 54 are plain copies; the live check of a
  named fork (see "Finds more") covers the case that matters
- Keeping only the small rows of the repository file after the build (60 MB): `setup --renew` needs the large rows again,
  so the cut would cost a download of 98 MB at every renewal
- Putting a kept description's words into `text`, which the lexical relevance reads (20 December 2026, 39 searches):
  52 of the 7,305 rows that the lexical rankings read (0.7 %) had description words that `text` lacks, all entries of live
  curated lists that GitHub was not read for; none ended in the first 40, with the words 10 readings would rise 1 to 5
  places and none into the first ten of its list. (75 more rows have such a description only after the last lexical
  ranking, 65 of them because today's GitHub read renews the description and not `text`; nothing reads `text` then)
- Carrying a description over when two rows of one repository join: in the same 39 searches 347 joins
  (`channels.into_pool` 295, `channels.place` 39, `enrich.refresh` 13) and 298 more in `semantic.fuse`, which runs
  only when no model answered (27 searches with `--no-model`); in none was the kept row's description `?` while the
  leaving row had one

## Ideas, not planned
- Free-text conditions (`must`, `must_not`) in a project file, once there is a way to trust a project file
- Follow a tool you depend on: warn when it is archived, changes its license or gets a better alternative
- Suggest how to combine several found tools for one project
- Share anonymous exam questions between users
