"""Markdown report of the exam (pure; `builtalready --exam`): `body` and its tables.

Per arm: a summary (denominator `n - unmeasured`, Wilson 95 % interval, MRR@10, difference from
the previous run), a paired comparison (exact McNemar), a breakdown by tier (star tier), the "no
tool exists" questions and a table of the questions. The tables hold no query text and no
repository name; only the `--details` rows do."""

from typing import Any, NamedTuple

from builtalready.core.judgment.coverage import TITLE
from builtalready.core.safe_text import cell as clean
from builtalready.eval import conditions, exam_file, rules
from builtalready.eval.stats import mcnemar, wilson

Counts = dict[str, dict[str, Any]]


class Results(NamedTuple):
    """The questions of a run and their measurements, one per question and arm."""

    questions: list[exam_file.Question]
    measurements: list[rules.Measurement]


def _ratio(hits: int, n: int, unmeasured: int) -> str:
    denominator = f"{n}" if not unmeasured else f"({n}-{unmeasured})"
    lower, upper = wilson(hits, n - unmeasured)
    return f"{hits}/{denominator} [{lower:.2f}-{upper:.2f}]"


def _diff(now: dict[str, Any], before: dict[str, Any] | None, field: str) -> str:
    if not isinstance(before, dict) or not isinstance(before.get(field), int | float):
        return ""  # no previous run, or its record has no such number
    if now["unmeasured"] or before.get("unmeasured") != 0:
        return " (not comparable)"
    diff = now[field] - before[field]
    if field == "mrr":
        return " (=)" if diff == 0 else f" ({diff:+.2f})"
    return " (=)" if diff == 0 else f" ({diff:+d})"


def summary_table(now: Counts, before: Counts | None) -> str:
    """Return per arm the top 10, the top 3, MRR@10 and the unmeasured count.

    A rate is x/(n-u) with its Wilson 95 % interval. With the previous run the difference is
    shown too (not comparable if either run has an unmeasured question). An arm without hit
    questions is left out."""
    rows = ["| arm | top 10 | top 3 | MRR@10 | unmeasured |", "|---|---|---|---|---|"]
    for mode, counted in now.items():
        if not counted["n"]:  # no hit question on this arm (only no-tool questions, or none)
            continue
        earlier = (before or {}).get(mode)
        cells = [
            _ratio(counted[field], counted["n"], counted["unmeasured"])
            + _diff(counted, earlier, field)
            for field in ("top10", "top3")
        ]
        cells += [
            f"{counted['mrr']:.2f}{_diff(counted, earlier, 'mrr')}",
            str(counted["unmeasured"]),
        ]
        rows.append(f"| {mode} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def paired_table(now: dict[str, dict[str, list[int]]], before: dict[str, Any] | None) -> str:
    """Return the paired comparison with the previous run.

    Per arm it gives the number of questions that hit only before and only now, and the exact
    McNemar p. It is empty without a previous run."""
    if not before:
        return ""
    rows = ["| arm | top 10: only before / only now (p) | top 3 |", "|---|---|---|"]
    for mode, hits in now.items():
        cells = []
        for field in ("top10", "top3"):
            pair = rules.paired(hits, before.get(mode), field)
            cells.append(f"{pair[0]} / {pair[1]} (p={mcnemar(*pair):.2f})" if pair else "-")
        rows.append(f"| {mode} | " + " | ".join(cells) + " |")
    return "Paired comparison (exact McNemar):\n\n" + "\n".join(rows)


def tier_table(questions: list[exam_file.Question], measurements: list[rules.Measurement]) -> str:
    """Return the top 10 and top 3 per tier and arm for the questions that have a tier.

    It is empty if no question has one."""
    tiers = sorted(
        {str(question["tier"]) for question in questions if question["tier"] is not None}
    )
    if not tiers:
        return ""
    rows = ["| tier | arm | top 10 | top 3 |", "|---|---|---|---|"]
    arms = list(dict.fromkeys(measurement["mode"] for measurement in measurements))
    for tier in tiers:
        numbers = {question["no"] for question in questions if str(question["tier"]) == tier}
        by_tier = rules.counts(
            [measurement for measurement in measurements if measurement["no"] in numbers], arms
        )
        for mode, counted in by_tier.items():
            cells = [
                _ratio(counted[field], counted["n"], counted["unmeasured"])
                for field in ("top10", "top3")
            ]
            rows.append(f"| {clean(tier)} | {mode} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def none_line(now: Counts) -> str:
    """Return the line on the "no tool exists" questions.

    Per arm it gives the candidates shown in the top 3. The tool cannot say "none" with
    confidence yet, and these questions stay out of the hit denominator. It is empty if there is
    no such question."""
    absent = {mode: counted["none"] for mode, counted in now.items() if counted["none"]["n"]}
    if not absent:
        return ""
    cells = [
        f"{mode} {no_tool['shown']}/{3 * (no_tool['n'] - no_tool['unmeasured'])}"
        for mode, no_tool in absent.items()
    ]
    n = next(iter(absent.values()))["n"]
    return (
        f"No-tool questions ({n}; not part of the hit rate), candidates shown in the top 3: "
        + " · ".join(cells)
    )


def question_table(
    questions: list[exam_file.Question], measurements: list[rules.Measurement]
) -> str:
    """Return per question its number, difficulty, tier and the rank of the first accepted answer
    on each arm.

    In a cell, `-` means no accepted answer in the top 10, `?` unmeasured, `*` the best answer
    is in the top 3, and `none:k` that k candidates were shown in the top 3 of a no-tool
    question."""
    used_modes = {measurement["mode"] for measurement in measurements}
    arms = [mode for mode in rules.MODES if mode in used_modes]
    ranks = {
        (measurement["no"], measurement["mode"]): _rank_cell(measurement)
        for measurement in measurements
    }
    rows = [
        "| question | difficulty | tier | " + " | ".join(arms) + " |",
        "|---|---|---|" + "---|" * len(arms),
    ]
    for question in questions:
        values = [ranks.get((question["no"], mode), "") for mode in arms]
        labels = " | ".join(
            clean(question[field]) if question[field] is not None else ""
            for field in ("difficulty", "tier")
        )
        rows.append(f"| {question['no']} | {labels} | " + " | ".join(values) + " |")
    return "\n".join(rows)


def _rank_cell(measurement: rules.Measurement) -> str:
    if measurement["status"] == "unmeasured":
        return "?"
    if measurement["none"]:
        return f"none:{measurement['shown']}"
    return (
        f"{measurement['rank']}{'*' if measurement['top3'] else ''}" if measurement["rank"] else "-"
    )


def body(
    record: dict[str, Any],
    results: Results,
    previous: dict[str, Any] | None,
    details: bool,
) -> str:
    """Return the report of a run below its headline.

    It is the call and model answer lines, the diff note, the summary, and the paired, no-tool,
    condition, tier and question tables. `details` adds the rows with queries and names."""
    before, note = rules.comparison(record, previous)
    before = before or {}
    parts = []
    if record["model"]["on"]:
        answer = record["model_answer"]
        tally = f"{answer['fresh']} fresh, {answer['cache']} from cache, {answer['failed']} failed"
        parts.append(f"Model answer: {tally}{rules.family_breakdown(answer)}")
    parts.append(_call_line(record["call"], record["retried"]))
    parts.append(f"{note}\n\n{summary_table(record['counts'], before.get('counts'))}")
    tables = (
        paired_table(record["hit"], before.get("hit")),
        none_line(record["counts"]),
        conditions.table(record["counts"]),
        tier_table(*results),
        question_table(*results),
    )
    parts.append("\n" + "\n\n".join(table for table in tables if table))  # a blank line between
    if details:
        parts.append(f"\n{TITLE}\n|---|---|---|---|---|---|")
        parts.append(
            "\n".join(
                f"| {measurement['no']} {measurement['mode']}: "
                + " | ".join(map(clean, measurement["row"]))
                + " |"
                for measurement in results.measurements
            )
        )
    return "\n".join(parts)


def _call_line(call: dict[str, Any], retried: int) -> str:
    """Return the line with the call counts, the GitHub cache and the retries."""
    row = f"Calls: {call['https']} HTTPS, {call['process']} GitHub CLI, {call['model']} model"
    if (github := call.get("github_cache")) is not None:
        unwritable = (
            f", {github['unwritable']} could not be written to disk" if github["unwritable"] else ""
        )
        row += (
            f" · GitHub cache: on ({github['disk']} from disk, "
            f"{github['network']} from the network{unwritable})"
        )
    else:
        row += " · GitHub cache: off"
    return row + f" · unmeasured and retried: {retried}"
