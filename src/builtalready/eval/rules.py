"""Pure rules of the exam (`builtalready --exam`).

Counts top 10, top 3 and MRR@10 per arm (a hit and its state
come from `gold_queries.evaluate`; an unmeasured question stays out of the denominator), counts
apart the candidates shown in the top 3 for "no tool exists" questions, and says whether the
previous run can be compared (experiment conditions, unmeasured questions). The tables are in
`eval.report`; the exam file is read by `eval.exam_file`. The default output holds no query text
and no repository name, only numbers and question numbers."""

from collections.abc import Iterable
from typing import Any

from builtalready.core.result import MODEL_UNAVAILABLE, Findings, missing_sources
from builtalready.core.safe_text import sanitize
from builtalready.eval import conditions
from builtalready.eval.exam_file import Question
from builtalready.eval.gold_queries import evaluate, hit
from builtalready.eval.stats import mrr

Measurement = dict[str, Any]  # no, mode, status, top3, rank, none, shown, row
BASELINE = (
    "sentence-names",
    "sentence-query",
)  # with the model on: only the name guesses, only the model queries
ORACLE = "sentence-oracle"  # ceiling: the human-written `spec`, sent through the caller's spec path
WEB = "sentence-web"  # full product plus the web producer (`BUILTALREADY_EXAM_WEB=1` turns it on)
MODES = ("short-off", "short-on", "sentence-off", "sentence-on", *BASELINE, ORACLE, WEB)
CONDITION = (  # two runs that differ in any of these are not compared
    "model",
    "cache",
    "no_model_env",
    "area",
    "catalog",
    "fresh",
    "need",
    "hubs",
    "embeddings",
    "channel",
    "experiment",
    "suggestion_family",
)


def kind(mode: str) -> str:
    """Return the query kind of an arm: `short` or `sentence`."""
    return mode.split("-", 1)[0]


def modes(model: bool, oracle: bool = False, web: bool = False) -> list[str]:
    """Return the arms to run.

    With the model off (`--no-model`) the arms with the model and the baselines drop. The oracle
    arm runs only if a question has a `spec` (`oracle`), the web arm only if asked (`web`)."""
    requested = {ORACLE: oracle, WEB: web}
    return [
        mode for mode in MODES if (model or mode.endswith("-off")) and requested.get(mode, True)
    ]


def is_fit(question: Question, mode: str) -> bool:
    """Tell whether the arm measures the question.

    The question needs a text of the arm's kind; on the oracle arm it also needs a `spec`."""
    return bool(question[kind(mode)]) and (mode != ORACLE or question.get("spec") is not None)


def model_enabled(mode: str) -> bool:
    """Tell whether the arm turns the model path on.

    These are the `-on` arms of the product, the baselines, the oracle and the web arm."""
    return mode.endswith("-on") or mode in (*BASELINE, ORACLE, WEB)


def measurement(question: Question, mode: str, result: Findings) -> Measurement:
    """Return the result of one question on one arm.

    It holds the status (passed, missed or unmeasured; `none` for a no-tool question), whether
    the best answer is in the top 3, the rank of the first accepted answer, the number of
    candidates shown in the top 3, whether the model failed, and the detail row (it holds text and
    names, so only `--details` prints it).

    Measurability does not depend on the hit. If a source could not be scanned, or the model
    failed on an arm with the model, the question is unmeasured even if it hit. Rates, the Wilson
    interval and MRR then use the same fully measured set of questions."""
    text, shown = question[kind(mode)], min(3, len(result["candidates"]))
    failed = model_enabled(mode) and str(result.get("model") or "").startswith(MODEL_UNAVAILABLE)
    unmeasured = failed or bool(missing_sources(result))
    shared = {"no": question["no"], "mode": mode, "shown": shown, "model_failed": failed}
    shared |= conditions.measurement_extras(question, result, unmeasured)
    if question["none"]:
        row = [text, f"none: {shown} candidates shown in the top 3", "-", "-", "-", "-"]
        return shared | {
            "status": "unmeasured" if unmeasured else "none",
            "top3": False,
            "rank": None,
            "none": True,
            "row": row,
        }
    state, top3, row = evaluate({"text": text, "accepted": question["accepted"]}, result)
    found = hit(result["candidates"], question["accepted"])
    if unmeasured:
        state, top3, found = "unmeasured", False, None
    return shared | {
        "status": state,
        "top3": top3,
        "rank": found[0] if found else None,
        "none": False,
        "row": row,
    }


def counts(measurements: Iterable[Measurement], arms: Iterable[str]) -> dict[str, dict]:
    """Count per arm.

    The counts are `n` (questions that are not no-tool), `unmeasured`, top 10 and top 3 (both
    over `n` - `unmeasured`) and `mrr` (MRR@10, same denominator). No-tool questions are counted
    apart (`n`, `shown` in the top 3, `unmeasured`) and stay out of the hit denominator."""
    groups: dict[str, list[Measurement]] = {mode: [] for mode in arms}
    for measurement in measurements:
        groups[measurement["mode"]].append(measurement)
    return {mode: _mode_counts(group) for mode, group in groups.items()}


def _mode_counts(group: list[Measurement]) -> dict[str, Any]:
    ordinary = [measurement for measurement in group if not measurement["none"]]
    no_tool = [measurement for measurement in group if measurement["none"]]
    measured = [measurement for measurement in ordinary if measurement["status"] != "unmeasured"]
    return {
        "n": len(ordinary),
        "unmeasured": len(ordinary) - len(measured),
        "top10": sum(measurement["status"] == "passed" for measurement in measured),
        "top3": sum(bool(measurement["top3"]) for measurement in measured),
        "mrr": round(mrr((measurement["rank"] for measurement in measured), len(measured)), 4),
        "none": {
            "n": len(no_tool),
            "shown": sum(
                measurement["shown"] for measurement in no_tool if measurement["status"] == "none"
            ),
            "unmeasured": sum(measurement["status"] == "unmeasured" for measurement in no_tool),
        },
        "conditions": conditions.counts(group),
    }


def hit_counts(measurements: Iterable[Measurement]) -> dict[str, dict[str, list[int]]]:
    """Return per arm the numbers of the questions that hit in the top 10 and in the top 3 and of
    those unmeasured.

    The history stores them for the paired comparison; they hold no text and no names."""
    result: dict[str, dict[str, list[int]]] = {}
    for measurement in measurements:
        numbers = result.setdefault(
            measurement["mode"], {"top10": [], "top3": [], "unmeasured": []}
        )
        for field, flag in (
            ("top10", measurement["status"] == "passed"),
            ("top3", bool(measurement["top3"])),
            ("unmeasured", measurement["status"] == "unmeasured"),
        ):
            if flag:
                numbers[field].append(measurement["no"])
    return result


def family_condition(family: dict[str, int]) -> dict[str, str]:
    """Return the condition for the family of the suggestion.

    If a family other than Codex was used (for example "claude" or "claude+codex") the field is
    set. With only Codex or no suggestion there is no field, like in records from before this
    condition existed: those still compare. Exams run with different families are not compared."""
    used = sorted(name for name, n in family.items() if name and n)
    return {"suggestion_family": "+".join(used)} if set(used) - {"codex"} else {}


def family_breakdown(answer: dict[str, Any]) -> str:
    """Return the family part of the model answer line (" · family: claude 2, codex 18").

    It is empty if the answer has no family."""
    family = answer.get("family") or {}
    return (
        " · family: " + ", ".join(f"{name} {n}" for name, n in sorted(family.items()))
        if family
        else ""
    )


def comparison(record: dict[str, Any], previous: dict[str, Any] | None) -> tuple[dict | None, str]:
    """Return the part of the previous run that can be compared ({"counts", "hit"}) and a note.

    If the experiment conditions (`CONDITION`) differ, nothing is compared. If the model state
    differs (how many sentences used the model, how many failed), the arms with the model and
    the baselines drop."""
    if not previous:
        return None, "Diff: no previous run of this exam"
    day, version = (sanitize(previous.get(key, "?"))[:40] for key in ("date", "version"))
    current, earlier = record["conditions"], previous.get("conditions")
    earlier = earlier if isinstance(earlier, dict) else {}
    if different := [key for key in CONDITION if earlier.get(key) != current.get(key)]:
        return None, (
            f"Diff: the previous run ({day}, version {version}) ran under other "
            f"conditions ({', '.join(different)}): not comparable"
        )
    comparable = {
        key: dict(previous[key]) if isinstance(previous.get(key), dict) else {}
        for key in ("counts", "hit")
    }
    note = f"Diff from the previous run ({day}, version {version})"
    if previous.get("model") != record["model"]:
        for mode in [name for name in MODES if model_enabled(name)]:
            for section in comparable.values():
                section.pop(mode, None)
        note += "; model state differs, arms with the model are not comparable"
    return comparable, note


def paired(now: dict[str, list[int]], before: object, field: str) -> tuple[int, int] | None:
    """Compare two runs on the same questions.

    Return (hits only before, hits only now). Return None if either run has an unmeasured
    question or the record is incomplete."""
    if not isinstance(before, dict) or not all(
        isinstance(before.get(key), list) for key in (field, "unmeasured")
    ):
        return None
    if before["unmeasured"] or now["unmeasured"]:
        return None
    old, new = set(before[field]), set(now[field])
    return len(old - new), len(new - old)
