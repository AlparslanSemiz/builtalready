"""The exam file: reads it and turns it into checked questions (`eval.exam` runs them).

No error message holds a text or a repository name of the file."""

import hashlib
from pathlib import Path
from typing import Any

from builtalready.core.safe_text import sanitize
from builtalready.eval import conditions
from builtalready.infra import errors
from builtalready.infra.files import parse_toml
from builtalready.llm import need_spec

Question = dict[str, Any]  # no, accepted, difficulty, tier, none, short, sentence
KINDS = ("short", "sentence")
EXTRA_FIELDS = ("violating", "near", "note", "spec")  # optional question fields (`eval.conditions`)


def read(path: Path) -> tuple[str, list[Question]]:
    """Return (content digest, questions) of the exam file.

    A relative path is resolved once against the working directory, and the file is read once, so
    digest and content come from the same bytes. An unreadable, malformed or empty file exits
    with a message that holds no text of the file."""
    path = (Path.cwd() / path.expanduser()).resolve()
    try:
        payload = path.read_bytes()
    except OSError:
        errors.stop("cannot read the exam file")
    try:  # a TOML or UTF-8 error is a ValueError too; its message holds no text
        return hashlib.sha256(payload).hexdigest()[:16], _specs(questions(parse_toml(payload)))
    except ValueError as error:
        errors.stop(f"malformed file: {sanitize(error)}")


def _specs(questions: list[Question]) -> list[Question]:
    """Check the human-written `spec` of the oracle arm against the schema, like a caller's spec.

    A malformed one is replaced by a short reason: that question is unmeasured on the oracle arm
    and the exam goes on."""
    for question in questions:
        if question.get("spec") is not None:
            try:
                question["spec"] = need_spec.parse_input(question["spec"])
            except (TypeError, ValueError) as error:
                question["spec"] = f"malformed spec ({type(error).__name__})"
    return questions


def questions(data: dict[str, Any]) -> list[Question]:
    """Turn the parsed exam file into questions.

    Two layouts. One table per need (`short`, `sentence`, `accepted`, optional `difficulty`,
    `tier`, `expected`; the table name is free). Or the golden layout (`[[query]]` with `text`,
    `kind`, `accepted`): a short and a sentence row in a row with the same `accepted` make one
    question. A "no tool exists" question has `accepted = []` and `expected = "none"`. A
    malformed or empty file raises `ValueError`; the message holds no query text."""
    if isinstance(data.get("query"), list) and all("kind" in row for row in data["query"]):
        result = _golden_layout(data["query"])
    else:
        tables = [
            value
            for value in data.values()
            if isinstance(value, list) and value and isinstance(value[0], dict)
        ]
        if len(tables) != 1:
            raise ValueError("the exam file must have exactly one question table")
        result = [_verify(i, row) for i, row in enumerate(tables[0], 1)]
    if not result:
        raise ValueError("the exam file has no questions")
    return result


def _golden_layout(rows: list[dict[str, Any]]) -> list[Question]:
    merged: list[Question] = []
    for i, row in enumerate(rows, 1):
        if (row_kind := row.get("kind")) not in KINDS:
            raise ValueError(f"row {i}: kind is neither short nor sentence")
        last = merged[-1] if merged else None
        if not last or last["accepted"] != row.get("accepted") or row_kind in last:
            last = {
                field: row.get(field)
                for field in ("accepted", "difficulty", "tier", "expected", *EXTRA_FIELDS)
            }
            merged.append(last)
        last[str(row_kind)] = row.get("text")
        last |= {
            field: row[field] for field in EXTRA_FIELDS if row.get(field) is not None
        }  # on either row
    return [_verify(i, question) for i, question in enumerate(merged, 1)]


def _verify(number: int, question: dict[str, Any]) -> Question:
    accepted, absent = question.get("accepted"), question.get("expected") == "none"
    texts = {text_kind: question.get(text_kind) for text_kind in KINDS}
    if question.get("expected") not in (None, "none"):
        raise ValueError(f'question {number}: expected can only be "none"')
    if not (isinstance(accepted, list) and all(isinstance(name, str) for name in accepted)):
        raise ValueError(f"question {number}: accepted is not a list of strings")
    if bool(accepted) == absent:
        raise ValueError(f'question {number}: accepted is empty if and only if expected is "none"')
    if not any(texts.values()) or not all(
        text is None or isinstance(text, str) for text in texts.values()
    ):
        raise ValueError(f"question {number}: no short or sentence string")
    for field in ("difficulty", "tier"):
        if (value := question.get(field)) is not None and not isinstance(value, str | int):
            raise ValueError(f"question {number}: {field} is neither a string nor a number")
    extra = {key: question.get(key) for key in ("difficulty", "tier")} | conditions.fields(
        number, question
    )
    return {"no": number, "accepted": accepted, **extra, "none": absent, **texts}
