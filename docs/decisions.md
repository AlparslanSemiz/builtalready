# Measured and decided against

Ideas that sounded good, were measured and were not taken. Read this before you propose a change to ranking, sources or
the catalogs. A new measurement can reopen any of them.

- Small repositories without a push in two years, and those with fewer than 10 stars: half a million old rows with 10 to 49
  stars hold none of 929 accepted tools; rows under 10 stars would cost 0.5 to 1.7 GB for at most 5
- Show HN as its own source: none of the 10 tools behind 14 missed questions has a Show HN post; the live Hacker News
  search already includes them
- More of Stack Exchange than the download now brings by itself: the 10,000 questions of an older build named 31 of 929
  accepted tools and decided none of 157 questions
- Judging an exclusion from language statistics, build files or release file names (see [measurements.md](measurements.md))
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
  named fork covers the case that matters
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
