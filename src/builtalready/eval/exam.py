"""The permanent exam: `builtalready --exam <file> [--details] [--cache] [--no-model]
[--fresh-model]`.

The exam file lives outside the repository (layout: `eval.exam_file.questions`; a relative path is
resolved against the working directory). Each short and sentence query runs as its own arm, with
the model off and on; with the model on, the sentence also runs against both baselines
(`eval.arms`). What is unmeasured is measured once more; what then remains leaves the denominator
(exit code 2).

Each run is appended to the history file (`history_path`): date, version, exam digest, conditions
(`rules.CONDITION`), duration, calls, counts and the numbers of the questions that hit. The report
compares it with the previous run of the same exam under the same conditions (`eval.report`).

Neither the history nor the default output holds query text or repository names (`--details` prints
them). If the history or the cache cannot be written, the result is still printed, with a note."""

import argparse
import importlib.metadata
import os
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from builtalready.eval import arms, exam_file, history, report, rules
from builtalready.eval.arms import Meter, Scan
from builtalready.eval.gold_queries import measurement_report, model_state, model_summary
from builtalready.infra import disk_cache, errors, json_schema, jsonl, paths
from builtalready.infra.files import DATA, read_toml
from builtalready.infra.process import ProcessError, run
from builtalready.sources.local import catalog, embeddings, hub_index, needs

GOLDEN = "golden_queries.toml"
# Variables that change what a search does: part of the run conditions, so that only like runs
# are compared.
EXPERIMENT = (
    "BUILTALREADY_JUDGE",
    "BUILTALREADY_JUDGE_FAMILY",
    "BUILTALREADY_JUDGE_MODEL",
    "BUILTALREADY_RELEVANCE",
    "BUILTALREADY_RESERVE",
    "BUILTALREADY_WEB",
    "BUILTALREADY_WEB_MAP",
)


@dataclass(frozen=True)
class Settings:
    """Run options: detailed output, GitHub cache, arms with the model, skip the model cache,
    registry area (`--area`), hub index channel only (`--index-only`: no network, no model)."""

    details: bool = False
    cache: bool = False
    model: bool = True
    fresh_model: bool = False
    area: str | None = None
    index_only: bool = False


def flags(parser: argparse.ArgumentParser) -> None:
    """Add the exam flags to the `builtalready` parser."""
    parser.add_argument("--exam", type=Path, help="exam file: top 10 / top 3, arms, history")
    parser.add_argument(
        "--details", action="store_true", help="--exam: also print queries and repository names"
    )
    parser.add_argument("--cache", action="store_true", help="--exam: GitHub answers from disk")
    parser.add_argument("--fresh-model", action="store_true", help="--exam: skip the model cache")
    parser.add_argument("--index-only", action="store_true", help="--exam: hub index only")


def settings(args: argparse.Namespace) -> Settings:
    """Return the exam settings from the parsed `builtalready` arguments."""
    model = not (args.no_model or args.index_only)
    return Settings(args.details, args.cache, model, args.fresh_model, args.area, args.index_only)


def golden(scan: Scan, model: bool = True) -> NoReturn:
    """`--golden`: measure the top 10 hit rate on the golden set (`GOLDEN`) and exit.

    Exit code: 0 PASSED, 1 FAILED, 2 UNMEASURED (`gold_queries.measurement_report`). This is a
    live run: it needs the network and does not run in CI (quota). The user's GitHub stars and
    the network answer cache are not used, so the measurement does not depend on a person. Local
    files are used: the Homebrew cache (at most 1 day old) and the local catalog if there is one
    (a frozen dump). The model path (`model`; `--no-model` turns it off) is measured apart for an
    A/B comparison. The model answer is in the user cache, so a second run on the same sentence
    does not call the model."""
    data = read_toml(GOLDEN)
    if problems := json_schema.validator("golden_queries")(data):
        errors.stop(f"{GOLDEN} does not match its schema: {problems}")
    pairs = [(row, scan(row["text"], model)) for row in data["query"]]
    report_text, code = measurement_report(pairs)
    print(f"{model_summary([result for _, result in pairs], model)}\n\n{report_text}")
    raise SystemExit(code)


def history_path() -> Path:
    """Return the exam history file (outside any repository)."""
    return paths.FILES["exam-history"].path()


def execute(path: Path, scan: Scan, options: Settings | None = None) -> None:
    """Run the exam, print the report and append the run to the history.

    If measurements stay unmeasured, exit with code 2."""
    options, started = options or Settings(), time.monotonic()
    scan = arms.index_scan if options.index_only else scan
    digest, questions = exam_file.read(path)
    directory = paths.cache_dir() / "github" if options.cache else None
    arm_names = _modes(questions, options)
    with disk_cache.enabled(directory) as github, arms.call_counter() as counter:
        meter = Meter(scan, counter, options.fresh_model)
        measurements, retried = measure(questions, meter, arm_names)
    call = counter | ({"github_cache": dict(github)} if options.cache else {})
    record = {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "version": _version(),
        "exam_digest": digest,
        "conditions": _conditions(options) | rules.family_condition(meter.model_answer["family"]),
        "model": _model_use(options, meter, measurements),
        "model_answer": meter.model_answer,
        "question": len(questions),
        "duration_s": round(time.monotonic() - started, 1),
        "call": call,
        "retried": retried,
        "counts": rules.counts(measurements, arm_names),
        "hit": rules.hit_counts(measurements),
    }
    results = report.Results(questions, measurements)
    _report(record, results, meter.model_results(), options.details)


def _model_use(
    options: Settings, meter: Meter, measurements: list[rules.Measurement]
) -> dict[str, Any]:
    """Return how the model was used: on, how many sentences used it, and where it failed."""
    used, failed = model_state(meter.model_results())
    failed_questions = {
        measurement["no"] for measurement in measurements if measurement["model_failed"]
    }
    return {
        "on": options.model,
        "used": used,
        "failed": len(failed),
        "failed_questions": sorted(failed_questions),
    }


def _report(
    record: dict[str, Any],
    results: report.Results,
    model_results: list,
    details: bool,
) -> None:
    """Print the report, append the run to the history and exit with 2 if anything is unmeasured."""
    print(
        f"Exam {record['exam_digest']}: {record['question']} questions · {record['version']} · "
        f"{record['duration_s']} s"
    )
    print(model_summary(model_results, record["model"]["on"]))
    previous = history.last_run(history_path(), record["exam_digest"])
    print(report.body(record, results, previous, details))
    if error := jsonl.append(history_path(), record):
        print(f"\nNote: could not write the history ({error}); the result is above")
    if remaining := sum(
        measurement["status"] == "unmeasured" for measurement in results.measurements
    ):
        print(
            f"builtalready --exam: {remaining} unmeasured after a retry, left out of the totals",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _modes(questions: list[exam_file.Question], options: Settings) -> list[str]:
    oracle = any(question.get("spec") is not None for question in questions)
    return rules.modes(options.model, oracle, os.environ.get("BUILTALREADY_EXAM_WEB") == "1")


def measure(
    questions: list[exam_file.Question], meter: Meter, modes: list[str]
) -> tuple[list, int]:
    """Measure every question on every arm; return the measurements and the number retried.

    An unmeasured measurement is forgotten (`Meter.forget`) and measured once more."""

    def measure_one(question: exam_file.Question, mode: str) -> rules.Measurement:
        return rules.measurement(
            question, mode, meter.result(mode, question[rules.kind(mode)], question.get("spec"))
        )

    measurements = [
        measure_one(question, mode)
        for question in questions
        for mode in modes
        if rules.is_fit(question, mode)
    ]
    by_number = {question["no"]: question for question in questions}
    unmeasured = [
        index
        for index, measurement in enumerate(measurements)
        if measurement["status"] == "unmeasured"
    ]
    for index in unmeasured:  # forget all first: arms share the scans of a text
        question = by_number[measurements[index]["no"]]
        meter.forget(question[rules.kind(measurements[index]["mode"])])
    for index in unmeasured:
        question = by_number[measurements[index]["no"]]
        measurements[index] = measure_one(question, measurements[index]["mode"])
    return measurements, len(unmeasured)


def _embeddings_signature() -> dict[str, Any] | str:
    """Return the number of index parts and the signature of the last one: enough to tell two
    indexes apart without reading gigabytes."""
    if not (parts := embeddings.parts(embeddings.embeddings_path())):
        return "off"
    return {"parts": len(parts), "last": history.file_signature(parts[-1])}


def _conditions(options: Settings) -> dict[str, Any]:
    """Return the experiment conditions; two runs that do not match are not compared."""
    return {
        "model": options.model,
        "cache": options.cache,
        "no_model_env": bool(os.environ.get("BUILTALREADY_NO_MODEL")),
        "area": options.area,
        "catalog": history.file_signature(catalog.catalog_path()),
        "fresh": history.file_signature(
            catalog.fresh_path()
        ),  # fresh catalog of the small-tool channel
        "need": history.file_signature(needs.needs_path()),
        "hubs": history.file_signature(hub_index.index_path()) if hub_index.is_enabled() else "off",
        "embeddings": _embeddings_signature(),
        "channel": "index only" if options.index_only else "product",
        "experiment": {
            name: value for name, value in sorted(os.environ.items()) if name in EXPERIMENT
        }
        or None,
    }


def _version() -> str:
    """Return the version of the measured code; in a source checkout also its commit, with
    `-dirty` if a tracked file has uncommitted changes."""
    version, checkout = importlib.metadata.version("builtalready"), DATA.parents[2]
    if not (checkout / ".git").exists() or not (checkout / "pyproject.toml").exists():
        return version
    git = ["git", "-C", str(checkout)]
    try:
        sha = run([*git, "rev-parse", "--short", "HEAD"], 10).strip()
        dirty = run([*git, "status", "--porcelain", "--untracked-files=no"], 10).strip()
    except (OSError, ProcessError):
        return version
    return f"{version}+{sha}{'-dirty' if dirty else ''}"
