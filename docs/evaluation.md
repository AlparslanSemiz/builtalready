# Evaluation

Ranking and prompts look fine until you measure them. Every change to them needs numbers.

## Exams

An exam is a TOML file with needs and accepted answers:

```toml
[[need]]
short = "broken link checker markdown"
sentence = "I want to find dead links in our markdown documentation before every release."
accepted = ["lycheeverse/lychee", "tcort/markdown-link-check"]
violating = ["owner/name: needs a hosted service"]   # optional: breaks a condition
```

Leave `accepted` empty and write `expected = "none"` for a need that no existing tool meets.

```sh
builtalready exam my-questions.toml             # hit rates and the difference from the last run
builtalready exam my-questions.toml --details   # per question
```

Reported per arm (short query or sentence, with and without a model): hits in the top 3 and top 10 with a 95 % interval,
mean reciprocal rank, unmeasured questions, and an exact McNemar test against the previous run on the same questions.

## Rules that keep the numbers honest

1. The author of the questions must not see the output of builtalready.
2. Accepted lists name every tool that really fits, not only the first one that comes to mind. A list that is too narrow
   makes a good result look like a miss.
3. Write the limits down before the run. A missed limit stays missed.
4. Sealed exams run once. Nobody who changes the code reads them before. After the run they become development material.
5. Keep three kinds of sets apart: development (tune on it), validation (check often), sealed (decide once).
6. Prefer lesser-known tools, drawn from a random sample of repositories and not from the author's memory. Needs for
   which no model, asked directly, names a fitting tool are rare (2 of 128 drafts, see below), so a set cannot be built
   from them: with a model a set shows mainly that the list stays right, not that the search finds more than the model.
7. Look at the questions behind a surprising number before you believe it.
8. After a run the first three tools of every miss are graded blindly: two graders who do not know which tool the answer
   key accepts and which the run listed. The report gives the number by the key and the number by the key or the graders
   side by side. The key itself is not changed.

## Results of the sealed exams

17 December 2026, the code that became 0.2.0. Every set ran once; its limits were written down before.

| Set | Questions | Measured | Result | Limit | |
|---|---|---|---|---|---|
| Conditions, first set | 20 | right tool in the top 10 | 18 | 18 | passed |
| | | right tool in the top 3 | 13 | 14 | **missed** |
| Conditions, second set (after fixing the cause) | 20 | top 10 | 20 | 18 | passed |
| | | top 3 (first place: 16) | 18 | 16 | passed |
| | | a tool that breaks a condition in the top 3 | 0 | at most 2 | passed |
| | | wrong "no strong candidate" | 0 | at most 1 | passed |
| No tool known | 30 | wrong "use" | 1 | at most 2 | passed |
| Lesser-known tools, deep search | 40 | top 10 | 29 | 24 | passed |
| Lesser-known tools, quick search, sentence | 45 | top 10 | 35 | 27 | passed |
| | | top 3 | 32 | 20 | passed |
| Lesser-known tools, quick search, a few words | 45 | top 10 (top 3: 26) | 31 | 15 | passed |
| Speed | 110 | median of a deep search | 136 s | 180 s | passed |
| | | 95th percentile of a quick search | 26 s | 60 s | passed |

Everyday needs, 17 December 2026, the code between 0.4.0 and 0.5.0: is the first result what an experienced engineer would
choose? 20 needs such as "back up a Linux server to S3" or "python retry backoff". The questions were written by the
developer of the tool, before any of them was searched, so this is weaker evidence than a sealed exam.

| | First place | Top 3 | A tool that breaks a condition in the top 3 |
|---|---|---|---|
| Deep search, sentence | 17 (limit 14) | 19 (limit 18) | 0 (limit 1) |
| Quick search, a few words | 17 | 20 | not asked |

With one model family: when Codex had reached its limit, 20 of the 40 lesser-known questions ran again with Claude alone.
The right tool was in the top 10 13 times instead of 14, and in the top 3 12 times instead of 14.

The same questions again with the code of 0.6.0 (every second one, Claude alone): everyday needs, first place 10 of 10
(before 9); lesser-known tools, top 3 8 of 10 (before 7), top 10 9 (before 8). No question lost its place.

### Quick search with the relevance check, the code that became 0.7.0

17 December 2026, Claude alone. Both sets were sealed and ran once; the limits were written down before.

| Set | Questions | Measured | Result | Limit | |
|---|---|---|---|---|---|
| Lesser-known tools, second set, sentence | 45 | top 3 (first place: 30) | 40 | 34 | passed |
| | | top 10 | 43 | 36 | passed |
| Needs the way agents type them | 32 | first place | 32 | 27 | passed |
| Speed | 85 | median | 24 s and 28 s | 25 s | **missed** |

The first set of lesser-known tools had 32 in the top 3 and 35 in the top 10 with 0.2.0. The agent-style set was too easy (eight
famous tools were right for most needs), so it says little. The first run of that set was stopped after 16 questions, before
anybody read a result, because the relevance check was still changing.

24 queries that agents really typed in trials have no list of right answers. A model graded the first ten results of all
compared rules without knowing which rule they came from (pooling). Share of fitting tools in the first five, of those that
could be there: 0.37 with 0.6.0, 0.78 now. The same model family answers the relevance question, so this number is friendlier
than the exams.

### Deep search: the relevance check before the judge, the code that became 0.7.0

The same 20 opened questions before and after, Claude alone. Ten lesser-known tools: first 6, top 3 8, top 10 9, as before,
with a third of the text for the judge. Ten needs with conditions: first 4 (before 5), top 3 7 (8), top 10 10 (9), tools that
break a condition in the top 3 0 (1). Two of the questions that fell show limits of the list and of the tool: for "a wiki
without a database server" nine other fitting wikis now stand before the only accepted one; for "a Git platform as a single
binary" Gitea stood ninth, because its README does not say that it is light. Since then the second look follows the README's
link to the documentation, and Gitea is second.

### Speed of the quick search: 0.7.1 and 0.7.2

The missed limit led to a look at every step. Six new needs, both versions after each other, the first one changing, with
empty caches and Claude for both model questions: median 28.6 s before and 16.8 s after, slowest 31.4 s and 18.2 s. With the
same recorded answers of the model both versions return the same candidates in the same order. This is a measurement of the
developer on one Mac, not a sealed exam; the missed limit stays in the table above.

### The local files read every query of the model, and ten needs from real use, the code after 0.8.1

18 December 2026. In a quick search the local catalogs and the hub index now also read your own text and every query the
model wrote. On 124 recorded quick searches this brought the right tool into the relevance check for 2 more questions and
took none out. Whether it may do harm was decided by a new sealed set: 50 needs by an author who had never seen the tool's
output (30 lesser-known tools, 12 known ones, 8 needs without a tool). The same questions ran once with the code before
and once with the change, both model families open; the limits were written down before.

| Measured | Before | With the change | Limit | |
|---|---|---|---|---|
| lesser-known (30): right tool in the top 3 | 30 | 30 | 20 | passed |
| lesser-known (30): right tool in the top 10 | 30 | 30 | 23 | passed |
| known (12): right tool first | 12 | 12 | 9 | passed |
| known (12): right tool in the top 3 | 12 | 12 | 11 | passed |
| questions in the top 3 before and not with the change | | 0 | at most 1 | passed |
| questions in the top 3, with the change minus before | | 0 | at least 0 | passed |
| median of a search | 20.5 s | 10 s | 20 s, and at most 1.5 s slower | passed, but see below |

What the numbers do not say: the set did not separate the two versions. The code before already had every right tool in the
top 3 (41 of 42 first), so the run shows that the change does no harm and nothing about its gain; the gain is the replay
number above. Why this set was so much easier than the earlier ones (40 of 45 in the top 3 the day before) is not studied
yet. The times do not compare the code: the change ran second and found the model's answers in the cache; 20.5 s is the
median with a model that has to answer. In two of the eight needs without a tool one candidate in the first ten was
marked as doing the job, with both versions.

The first set from real use ran the same day: ten needs out of the 31 different searches that were really typed into the
tool that week, with a list of right tools by an author who did not see the tool's results. Quick search, once, limits
written down before.

| Measured | Result | Limit | |
|---|---|---|---|
| right tool first | 10 of 10 | 6 | passed |
| right tool in the top 3 | 10 of 10 | 8 | passed |
| right tool in the top 10 | 10 of 10 | 9 | passed |
| questions with a tool that breaks a condition in the top 3 | 2 | at most 1 | **missed** |
| median of a search | 16 s | 20 s | passed |

The two questions: a secrets manager whose short-lived credentials need a paid license stood third (a quick search reads
names and descriptions only), and a Go program stood third for a need that asks for a Python library; the list marks that
one as doing only a part of the job, and only one tool did all of it. Seen in the same results and not counted by any
limit: in four of the ten lists a repository with 0 to 25 stars stands among the first five, between tools that thousands
use, because the relevance check orders by how well the description fits. Repositories that GitHub has renamed since the
catalog froze were listed under today's name in all eight cases of the list of right tools.

### Misses graded blindly, and why the newest sealed set was easy

19 December 2026. Two questions stood open after the runs above: how many counted misses are defects of the answer key,
and why the set of 50 needs gave the right tool in the top 3 for 42 of 42.

**The misses.** All 19 needs of three stored quick-search runs whose accepted tool was not in the top 3, none left out. A
sheet per need held, in mixed order and without labels, the accepted tool, the three tools that the run had put first and
the tool from place 40 of the same list, each with name, description, topics and the start of its README. Two graders (two
Claude models, each alone, without the key) said for every tool whether somebody with this need could take it; a tool
counts as fitting only if both said yes. What the graders had to show was written down before: at least 80 % of the
accepted tools fitting (16 of 19) and at most 20 % of the tools from place 40 (1 of 19). They gave the same grade to 86 of
the 95 tools.

| Run | Misses outside the top 3 | of them: a fitting tool in the run's top 3 |
|---|---|---|
| first sealed quick-search set, questions run again with 0.7.3, sentence | 6 | 4 |
| the same, a few words | 8 | 8 |
| second set of lesser-known tools, the sealed run of 0.7.0 (45 needs) | 5 | 3 |

So 15 of the 19 misses are defects of the key: the run showed a tool that does the job and the key did not accept it. For
the sealed run of 0.7.0 that is 43 of 45 in the top 3 instead of 40. In all 19 needs the key accepts a single tool, and for
a need of a few words that is always too narrow. The four misses that stay, on today's code: one right tool is first, one
stands eighth, one is not found (the model's query says "JS", the tool's text "Javascript"), and for one the search puts
first a newer repository of the same organization that took over the accepted repository's old name; the accepted one
lives on under another name (seen only by its repository id: by name the two look like one renamed repository). The
graders are of one model family, which also answers the relevance question in some searches; that is why they worked
without labels and with two controls.

**The easy set.** Counted on the stored results of that set and of the set from the day before:

| Needs with a tool | Set of 17 December (45) | Set of 18 December (42) |
|---|---|---|
| the accepted tool came in by the model's own name guess | 35 (33 of them in the top 3) | 37 (37) |
| it had to be found another way | 10 (7) | 5 (5) |
| without a model: right tool in the top 3, top 10 | 8, 14 | 12, 17 |
| accepted tools per need | 1.2 | 3.6 |
| stars of the lesser-known tools, median | about 440 (lowest third) | about 2,000 |
| share of a need's words that stand in the tool's own description (English needs), median | 0.21 | 0.08 |

The set was easy because the model knows its tools: when the model names the tool, the search only has to look the name
up (70 of 72 such needs in the top 3 in both sets together, against 12 of 15 where the search had to find it). Only five
needs of the newest set test the search itself. The needs are not worded like the tools' texts, and without a model the
set is hard. Its key is wide, as rule 2 asks: counting only the first accepted tool it would give 38 of 42. Not
separated from all this: the two sets ran on different versions and with another model family answering first.

**The next set, and what it showed before it ran.** The plan was a set whose largest group are needs that no model answers
by name, because only there the search itself decides. The author (who never saw the tool's output) drew the
lesser-known tools from a random sample of 1,161 maintained repositories with 200 to 1,000 stars, wrote the need that
each tool answers, and asked two models directly, without tools, which repositories do it. Of 128 such drafts, 2 were
needs where neither model named a fitting tool. For the 30 needs that went into the set, one model named an accepted
tool in 30 and the other in 28. So the set of 19 December 2026 has 2 needs of the wanted kind, 30 lesser-known ones
that a model names (first accepted tool: 400 stars in the median, 2.4 accepted tools per need), 10 known ones and 8
without a tool, all in English; it is sealed and waits for a change that needs it.

What this says about the tool: finding a name is rarely what a search adds to a model. What it adds is the check of
what the model names (does the repository exist, is it the one that was meant, is it alive, which package installs it)
and the proof of conditions. A sealed set therefore decides mainly on harm, and what a change gains has to be counted
on the list itself: a gone repository, a copy or a namesake among the first ten.

A description from another source that GitHub lacks (20 December 2026): `enrich_all` replaced it with `?` for 71 of
1,389 rows read in 24 searches. The fix was measured twice, main against the fix on `real-use-2026-w51` and
`sealed-test-3`, limits written down before each run. The first run held its limits on the lists (no top-3 or top-10
hit lost; first-ten rows with a lost description 3 to 0) but missed two limits on side effects that it measured badly:
exit codes compared question by question while three searches shared GitHub's search quota, and GitHub reads that left
out rows read by GraphQL and so depended on which arm met a cold cache. The limit "every exit code equal to main's" was
missed in 8 of 60 questions and 3 of 14 searches, each an exit 3 for the quota in one arm only, both ways, with equal
totals (2 of 10, 3 of 50). The limit "REST, search and cache reads at most 1 % above main" was missed on one set with
7,725 against 5,195 (+49 %), while real requests were 659 against 1,545. The second run, one search at a time and each
arm on its own copy of the same cache, held all four: no hit lost, lost descriptions 193 to 0 and first-ten rows with
one 4 to 0 in 74 searches, no exit code of the fix that main did not have, 862 GitHub requests in both arms.

The three places that its review named were counted next, on main with an instrumented run that is not committed (39
searches, 7,308 rows; rule written before the count: no first-ten row and under 1 % of the rows it could touch, else it
stays open). Words of a kept description missing from `text` when a lexical ranking reads it: 52 of 7,305 rows, none in
the first 40; joins that lose a description: 0 of 645 (298 in 27 more searches without a model); a GitHub description
that is only the name over a better one: 7 of 3,298, none in a first ten. A row that GitHub is not read for showing the
text of a list, a collection or a question site: 409 rows (5.7 %), none in a first ten, so it stays open (`ROADMAP.md`).

### Stricter proofs, replayed on stored results

24 December 2026. The rules that prove a condition (license, topics, quotes, dropped choices) became stricter after a review
found wrong proofs. Both versions ran offline on the same stored inputs: 104 judged searches with the judge's raw answers for
3,907 candidates (22,412 conditions). 17 conditions went from met to open, none the other way, and 6 candidates from `fit` to
`job_proven`; the 67 searches with a fitting tool all kept one. All 17 had been met by topics alone or by topics that only
resemble the condition: 8 "reverse tunnel to your own VPS" without a word about a VPS; the others (`deduplicated` for
"deduplication", `encryption` for "encrypted backups") are probably true and now wait for a quote. Of 1,621 quotes whose
README was still stored, the new negation rules rejected none, so there they show no harm and no gain. For 3,186 of the
candidates the README was no longer stored; there the accepted quotes stood in for it. In 300,000 random
cases an open condition became met or violated 600 times, 598 of them by the judge's own answer with a quote that stands in
the text ("cannot" now counts as a negation), 2 by exact topics.

A second round the same day was about sentences that deny without "no" or "not" ("unsupported", "missing", "planned") and
about "cannot be disabled", which says that the thing is there. The same replay, by then with 107 judged searches (3,909
candidates with the judge's raw answers, 22,422 conditions), before and after that round: 1 condition went from met to open,
none from open to met and none to or from violated; no label changed, and the 68 searches with a fitting tool kept one. The
one is a loss: "the secret value never enters the context window" for "secret values never exposed to the model". Among the
quotes accepted in the original runs 5 more became open, and 2 candidates went from `fit` to `job_proven`: "SQLite SQLite3"
stands in a list where SQLite3 is marked "todo". In the 300,000 random cases no open condition became met; 763 became
violated, as the judge had said, with a quote that stands in the text.

A third round added the rule that topics never overrule the judge's "violated". On the same data it changes 1 of 22,422
conditions, from met to open, and rightly: "uses PostgreSQL as the only backend" had been met by a topic although the README
names a "common broker backend (Redis, AMQP etc.)". No label changed. Should a verbatim quote be enough for "violated"? In
the stored answers 39 stated conditions (without the language ones) were called violated with a quote that stands in the
text, but stayed open. None of these quotes was a denial that the rules misread; they say what the tool is, and at least two
do not support the answer at all ("May be a python module path" for "requires an account"). So such a condition stays open.

A fourth round added that a violation which the judge reports and the code cannot confirm blocks `use` and eliminates
nothing. On the same data (3,909 candidates) 1 candidate lost its `fit`, and rightly: a tool built on PostgreSQL for a need
that excludes a separate database server. 2 were eliminated before and are open now: one whose license is not known, and a
library for a need that wants a server ("a library, not a hosted service": a real violation that the stricter rule no longer
recognises). No condition went from open to met, and the 68 searches with a fitting tool kept one.

What the quote check can do: it proves that the sentence exists and names the condition without a listed denial. It does not
understand language; the judge does. "We never allow operation except through Docker" still passes for "no Docker" if the
judge calls it met.

### Needs in other languages without a model: a rule that was not taken

18 December 2026. Without a model a need in Turkish, German or Spanish finds little, because the local files and the
semantic index are English. A rule was built that searches only with the English words of such a need (words counted in
the catalog, names kept). On the 90 needs it was built with, the right tool in the top 10 went from 9 to 22. A sealed
set then decided: 30 needs in the three languages, each also in English, by an author who had seen neither the tool's
output nor those 90 needs; no model, each version once, limits written down before.

| Measured | Before | With the rule | Limit | |
|---|---|---|---|---|
| Turkish and Spanish (20): right tool in the top 10 | 7 | 7 | at least 4 more | **missed** |
| German (10): right tool in the top 10 | 3 | 3 | not lower | passed |
| the English forms (30): a top-10 hit lost | | 0 | 0 | passed |
| needs in another language that get the "weak without a model" reason | 25 | 30 | 30 | passed |
| English forms taken for another language | 0 | 0 | 0 | passed |

Three needs got a better place and none a worse one, but nothing entered the top 10. By the rule written before the run
the word rule was not taken: its gain on the needs it was built with did not carry over. Only the wider language check
goes on (five Spanish needs were not recognised before). With a model the same needs do as well as in English, so the
answer for now stays: ask in English or keep a model on.

### Exclusions that READMEs do not state, the code after 0.7.2

18 December 2026. A study of every miss of the finished exams (48 in the newest run of each set) asked whether a tool is
ranked lower when its README does not say what it does not need ("no Docker", "no database server", "no JVM"). It is not:
an exclusion that the text never mentions lowers neither the label nor the place. Seven of the 19 misses that could be
traced were defects of the exams themselves (accepted lists that were too narrow). A plan to judge exclusions from language
statistics and build files was written, attacked by two independent reviewers and dropped: it would have called tools that
need a runtime clean (wrappers such as a Python package around a Java program) and tools that do not need it suspect (a Go
server with a TypeScript front end), for about one question of gain in 53 recorded deep searches.

Whether more is needed was then decided by a new sealed set: 20 needs by an author who had never seen the tool's output, 18
with an exclusion, 12 of them where most fitting tools do not state the exclusion in their README; accepted lists of 3 to 9
tools, each condition checked in manifests, default configurations or install documents. It ran once, deep search, sentence
arm; the limits were written down before.

| Measured | Result | Limit | |
|---|---|---|---|
| right tool in the top 10 | 20 of 20 | 15 | passed |
| right tool in the top 3 (first place: 19) | 20 of 20 | 12 | passed |
| a tool that breaks a condition in the top 3 | 0 | at most 2 | passed |
| a tool that breaks a condition first, with "use" | 0 | 0 | passed |
| "no strong candidate" or "inconclusive" although a right tool was found | 0 | at most 2 | passed |
| median of a deep search | 160 s | 180 s | passed |

What stands behind the numbers: the first tools have a median of about 6,800 stars (11 of 20 under 8,000, two over 20,000);
a median of 3.5 accepted tools stand in the top 10 of a question, and of the 57 tools listed as breaking a condition one
stands in a top 10. In 16 of the 20 results the first tool has an exclusion that its text does not mention: the order is right,
but the exclusion itself is not proven, and the verdict line says so since this version. The measuring environment had no
semantic index by mistake (the optional package was missing), so this is the tool without that channel.

### Agents with and without the plugin

18 December 2026, the plugin of 0.7.2. Twelve small coding tasks that the skill text had never been tuned on, written by
somebody who did not see the tool's output: a short script, and a request in the words of a normal user that names the
wanted output and never mentions libraries or searching. Nine tasks have a well-known library that does most of the work,
three are controls where a search would be wrong (a bug fix in the project's own logic, a rename, a changed text). The same
model (Claude Sonnet, headless, the same allowed tools) got every task once in a fresh folder without the plugin and once with
it. A hidden check then ran each result on three to six hard cases (for example a Turkish dotless i in a slug, a wrong IBAN
with a valid length, daylight saving in a time zone change); packages that the agent had used were installed for the check.

| | Without the plugin | With the plugin |
|---|---|---|
| Library tasks: searched with builtalready | 0 of 9 | 9 of 9 |
| took a library | 0 of 9 | 9 of 9 |
| own lines per task: median, smallest to largest, sum | 49, 19 to 133, 538 | 13, 7 to 24, 114 |
| passed the hidden check | 9 of 9 | 9 of 9 |
| added the library to the project's dependency file | – | 6 of 9 |
| seconds per task, median | 14 | 40 |
| Control tasks: searched | 0 of 3 | 0 of 3 |
| passed the hidden check | 3 of 3 | 3 of 3 |

What it does not say: one run per task and one model; the tasks are small, and the model wrote correct code by hand in all
nine, so the gain is less code of your own, not fewer mistakes; the agent was not allowed every install command, so "the
result runs as it was left" cannot be judged from these runs (four of nine did). In three of the nine tasks the library
was used but not written into `requirements.txt`. The skill has a sentence for that now. It was tried on the five Python tasks again, which
are the tasks that showed the gap, so this is an example and not a measurement: a first wording made the agent write two of
the five by hand again, because it was not allowed to install the package; with the wording that is in the skill it kept the
library in five of five and wrote it into `requirements.txt` in five of five (before: two of five). One of these five results
missed a hard case of the hidden check.

The sentence was then measured on tasks it was not written for (18 December 2026, the plugin of 0.8.1): nine new library
tasks (five Python, four JavaScript: phone numbers, JSON Schema, ISBN hyphens, edits of a YAML file, unit conversion, text
width in a terminal, CSS colours, unified diffs, Markdown) and two controls, written by somebody who had seen neither the
skill nor the tool's output. For each of the nine a hand solution of about 15 lines fails the hidden check. The limits were
written down before the run: searched in at least 8, a library taken in at least 7, at most one taken library missing from
the dependency file, at least 7 passing, both controls passing without a search or a library.

| Nine new library tasks, with the plugin, one run each | Result | Limit |
|---|---|---|
| searched with builtalready | 9 of 9 | at least 8 |
| took a library | 9 of 9 | at least 7 |
| added it to the project's dependency file | 9 of 9 | at most one missing |
| passed the hidden check | 9 of 9 | at least 7 |
| controls: no search, no library, passed | 2 of 2 | 2 of 2 |

The median of own lines was 17. What the runs also showed: only 2 of the 9 noted their choice with `builtalready chose`
(7 of 19 in the runs before), so the history does not learn what was taken. A sentence in the skill does not do that.

So the plugin got a reminder: at the end of a turn that searched and noted no choice, it asks once (the main agent at most
twice, at two different turns) for `builtalready chose`. The same nine tasks and two controls, one run each, limits
written down before:

| With the reminder | Result | Limit |
|---|---|---|
| noted a choice (4 after the reminder, 5 on their own) | 9 of 9 | at least 7 |
| the note names what the run really took | 9 of 9 | 9 of 9 |
| controls: no search, no reminder, passed | 2 of 2 | 2 of 2 |
| searched, took a library, added it to the dependency file | 9, 9 and 9 of 9 | at most one missing each |
| passed the hidden check | 8 of 9 | at least 8 |
| sessions of two turns (search and show first, decide in the second): no note in the first turn | 3 of 3 | 3 of 3 |
| sessions of two turns: a right note after the second turn | 3 of 3 | at least 2 |
| median time of a session | 36 s (36 s without it) | at most 15 s more |
| a stop without a search | 72 ms | at most 150 ms |

In the first version of the reminder one run had taken a package without a repository, which `chose` refused, and noted
`none` instead; `chose` now takes a package name as a result lists it. The run that failed the hidden check could not
install its library and got no reminder. All of this is one run per task with one model, in sessions that last under a
minute; whether real sessions note their choice is counted from the history.

A request in another language. 19 December 2026, the plugin of 0.9.0. The sources are English, so a need should reach
the tool in English. Six of the first nine library tasks were given with the request in Turkish (same files, same hidden
checks), once with the plugin as it is and once with one more sentence in the skill ("write the need in English, whatever
language the user writes in"); one run each, limits written down before:

| | Plugin as it is | With the sentence |
|---|---|---|
| searched | 5 of 6 | 6 of 6 |
| of those: every need written in English | 5 of 5 | 6 of 6 |
| took a library | 4 of 6 | 5 of 6 |
| passed the hidden check | 6 of 6 | 6 of 6 |

The agent wrote no need in Turkish without the sentence, so by the rule written before the run the sentence was not added.
Real use shows the same: the first 45 searches in the history are all in English. A need that does arrive in another
language is translated by the model; without a model the result says that it is weak and asks for English.

Whether English loses something where the tools themselves are described in another language was looked at once, without
an answer key: eight needs about Turkey's own systems (e-invoices, the identity number, court document files, central
bank rates, address data, spelling, morphology, legislation), each as a quick search with a model in Turkish and in
English. The same tool stood first in 6 of 8 (in the other two the first two changed places), and 32 of the 40 tools in
the first five were the same; neither language found a kind of tool that the other missed.

Without the plugin: what a project can carry. 19 December 2026, 0.9.1. The plugin lives in an agent's profile; the
question was whether a project can make its agents search with its own files only. The first twelve tasks again (nine
library tasks, three controls), the same model, one run each, in a profile with 48 other MCP servers, so the server's tools
were loaded on demand as in daily use. Four ways, each with its limit written down before its run (a search in at least 8
of 9, at most one control searched); the first and the last column are the runs of 18 December:

| Nine library tasks | Nothing | MCP server alone | MCP server and a line in `CLAUDE.md` | Skill in the project and the line | Skill and the plugin's hooks in the project's `.claude/` | Plugin |
|---|---|---|---|---|---|---|
| ran a search | 0 | 0 | 3 | 2 | 8 (opened the skill in 9) | 9 |
| took a library | 0 | 0 | 2 | 3 | 7 | 9 |
| own lines per task, median | 49 | 47 | 40 | 30 | 14 | 13 |
| passed the hidden check | 9 | 9 | 9 | 8 | 8 | 9 |
| seconds per task, median | 14 | 17 | 20 | 14 | 42 | 40 |
| controls that searched, of 3 | 0 | 0 | 0 | 0 | 0 | 0 |

The server was connected in all 24 sessions that had it and returned no error; the skill was listed in all 24 that had it;
the hook's sentence was in all 12 streams of the fifth way. So neither a tool in the list nor a sentence in `CLAUDE.md`
makes an agent search in a small task; the same sentence printed by a hook at the start of the session does, whether
the plugin or the project's own `.claude/settings.json` carries the hook. The MCP server stays what it was built as:
the way to call the search for an agent without a shell. The earlier "4 of 4 runs" for a line in `CLAUDE.md` came from
four runs of other tasks and is replaced by these numbers. Limits: one run per task, one model, small tasks, Claude
Code only; in the fifth way one run opened the skill and then wrote the code without a search, and one found a library that
the trial's sandbox did not let it install, wrote the code by hand and failed a hard case.

What the numbers do not say: the sets are small (20 of 20 still allows a true rate of 84 %), all questions come from one
author, and a question counts as a hit only if the tool is on its accepted list.

### One row per tool, 20 December 2026

A Homebrew formula whose head, homepage or source address is on GitHub has always merged with its repository row; one
without such an address now merges in a search without the judge (the judge runs in `--deep` unless
`BUILTALREADY_JUDGE=0`, and in any search with `BUILTALREADY_JUDGE=1`) when its stable URL is the release file of a
package that the repository confirms. The formula's homepage was tried on paper and rejected, because sibling repositories share one
(108 wrong pairs over the index and 6,109 cached repositories). Paired run, main then branch, one search at a time: 0
of 3 reruns showed a tool twice (main: 2), the namesake `iperf` stayed apart, all 10 pairs merged in 64 searches were
the same tool, and `real-use-2026-w51` and `sealed-test-3` lost no top-3 or top-10 hit (10/10 and 42/42 on both arms).

### Few dependents, and searches at the same time, 26 December 2026

30 needs drawn at random from the local history of one machine and 6 new ones, each run once; the last ordering step was then
replayed on the stored results with floors of 1 (the rule before), 2, 3, 5 and 10 dependents. With 2 and with every higher
floor the first ten changed in 6 of 36 and the first place in none. The rows that left a first five had 0 to 34 stars and 1 or
2 dependents. No answer key exists for these needs, so this shows what moves, not that the hit rate rises.

Of the 30 searches, five at a time, 9 met a used-up GitHub quota and took 54 seconds on average, the others 27. Six
processes with 8 real search calls each, at the same time: 20 of 48 calls were lost with the fixed wait of 30 seconds, 0 with the
wait for the real reset (one run each; the first began with 20 of 30 calls left, the second with 30).

The same day the model CLIs ran on Windows 11 for the first time: quick searches with Codex, one with Claude Code alone (17 s),
and a deep search (164 s, web search by Codex, judged by Claude, verdict `use`). Claude gets no web tools there.

## The sets in this repository

`src/builtalready/data/golden_queries.toml` (run with `builtalready --golden`) and `exams/development.toml` were used for
tuning. They protect against regressions; they do not show how good the tool is on new questions.
