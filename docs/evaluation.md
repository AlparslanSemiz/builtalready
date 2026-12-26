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

### Running one

`builtalready --exam FILE` asks every question of an exam file, with the model off and on, and prints how often a right answer is in
the top 3 and the top 10. It takes these options:

| Option | What it does |
|---|---|
| `--details` | also prints the queries and the names that were found; not for a sealed set |
| `--cache` | GitHub's answers come from disk, so that a second run compares the code and not the day |
| `--no-model` | only the arm without a model |
| `--fresh-model` | asks the model again instead of taking its stored answers |
| `--index-only` | measures the index of curated lists alone: no network, no model |
| `--area` | adds the sources of one area of the registry, as in a search |

`builtalready --golden` runs the small set in the repository. `builtalready exam --help` lists these options; the help of a
search leaves them out.

## Rules that keep the numbers honest

1. The author of the questions must not see the output of builtalready.
2. Accepted lists name every tool that really fits, not only the first one that comes to mind. A list that is too narrow
   makes a good result look like a miss.
3. Write the limits down before the run. A missed limit stays missed.
4. Sealed exams run once. Nobody who changes the code reads them before. After the run they become development material.
5. Keep three kinds of sets apart: development (tune on it), validation (check often), sealed (decide once).
6. Prefer lesser-known tools, drawn from a random sample of repositories and not from the author's memory. Needs for
   which no model, asked directly, names a fitting tool are rare (2 of 128 drafts, see [measurements.md](measurements.md)), so a set cannot be built
   from them: with a model a set shows mainly that the list stays right, not that the search finds more than the model.
7. Look at the questions behind a surprising number before you believe it.
8. After a run the first three tools of every miss are graded blindly: two graders who do not know which tool the answer
   key accepts and which the run listed. The report gives the number by the key and the number by the key or the graders
   side by side. The key itself is not changed.

## Results

Every measurement, with its date, its limits and what was decided from it, is in [measurements.md](measurements.md).

## The sets in this repository

`src/builtalready/data/golden_queries.toml` (run with `builtalready --golden`) and `exams/development.toml` were used for
tuning. They protect against regressions; they do not show how good the tool is on new questions.

The sealed sets are not in the repository, so nobody outside can repeat those numbers exactly. What you can do is write
your own questions in the format of `exams/development.toml` and run them the same way.
