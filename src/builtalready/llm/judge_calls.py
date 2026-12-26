"""How the judge is asked: family, model, time box, and the calls in parallel chunks.

The family is `BUILTALREADY_JUDGE_FAMILY=codex|claude` (only that one), otherwise the opposite of
the searcher (`routing.in_order`: the web family, else the suggestion family). If both searched, or
the opposite family fails, the remaining one judges and the note says so. Claude runs without tools
in an empty temp dir, model `BUILTALREADY_JUDGE_MODEL` (default sonnet), time box `TIMEOUT` s."""

import functools
import os
from collections.abc import Callable, Iterable

from builtalready.core.result import Result
from builtalready.infra import concurrency
from builtalready.llm import calls, failures, routing

VERSION = "2"  # part of the cache key; bump when the prompt changes
TIMEOUT = 90  # seconds per call
# environment variables
ADAPTER = "BUILTALREADY_JUDGE_FAMILY"
MODEL = "BUILTALREADY_JUDGE_MODEL"
Asker = Callable[[str], dict]
SEARCHER = "codex"  # first family of the suggestion step (the searcher if unknown)


def adapter(searcher: Iterable[str] = ()) -> tuple[tuple[str, ...], str]:
    """(families in order, Claude model). `BUILTALREADY_JUDGE_FAMILY` (codex | claude) means only
    that one (another value is an error); otherwise `routing.in_order("judge", searcher)`: a family
    that did not search first. No searcher means `SEARCHER`. Model: `BUILTALREADY_JUDGE_MODEL` or
    the default of the other calls."""
    choice = os.environ.get(ADAPTER, "").strip().lower()
    if choice and choice not in routing.JUDGE:
        known = ", ".join(routing.JUDGE)
        raise calls.ModelUnavailable(f"{ADAPTER}={choice[:20]} is none of {known}")
    families = (
        (choice,)
        if choice in routing.JUDGE
        else routing.in_order("judge", set(searcher) or {SEARCHER})
    )
    return families, os.environ.get(MODEL) or calls.CLAUDE_MODEL


def searchers(result: Result) -> set[str]:
    """The searching families: those that answered the web search, else the suggestion
    family (`SEARCHER` if unknown)."""
    if web := (result.get("web") or {}).get("family"):
        return set(web.split("+"))
    suggestion = (result.get("models") or {}).get("suggestion")
    return {suggestion if suggestion in routing.JUDGE else SEARCHER}


def _model(family: str, model: str) -> str:
    return model if family == "claude" else "-"


def ask_judges(
    prompts: list[str], searcher: set[str], ask: Asker | None, seconds: float | None = None
) -> tuple[calls.Answer, str, str]:
    """The judge's answer, model and note. Chunks run together, each through
    `calls.ask_family` (a given `ask` replaces only the first family). Candidates of a chunk
    that failed for good stay unjudged (`verdict.coverage` sees it); if all fail,
    `calls.ModelUnavailable`."""
    families, model = adapter(searcher)

    def chunk(prompt: str) -> calls.Answer:
        return calls.ask_family(
            families[:1] if ask else families,
            lambda family: _question(prompt, family, _model(family, model)),
            lambda family: ask or asker(family, _model(family, model), seconds),
        )

    answers, failed = _ask_twice(prompts, chunk)
    if not answers:
        raise calls.ModelUnavailable("; ".join(dict.fromkeys(failed)))
    first_family = answers[0].family
    same = searcher & {answer.family for answer in answers}
    family_note = (
        f"searcher and judge are the same family ({', '.join(sorted(same))})" if same else ""
    )
    failed += [note for answer in answers for note in answer.failed]
    data = {"items": [item for answer in answers for item in answer.data["items"]]}
    return (
        calls.Answer(data, "", first_family, list(dict.fromkeys(failed))),
        _model(first_family, model),
        family_note,
    )


def _ask_twice(
    prompts: list[str], chunk: Callable[[str], calls.Answer]
) -> tuple[list[calls.Answer], list[str]]:
    """The answers and the failure notes of all chunks, asked together. If some answered and some
    failed, the failure usually passes (an overloaded server): those are asked once more, except
    after a used-up time box."""
    answers, failed, again = _ask_together(prompts, chunk)
    if answers and again:
        more, more_failed, _ = _ask_together(again, chunk)
        answers, failed = answers + more, failed + more_failed
    return answers, failed


def _ask_together(
    prompts: list[str], chunk: Callable[[str], calls.Answer]
) -> tuple[list[calls.Answer], list[str], list[str]]:
    """One round: (answers, failure notes, prompts worth asking again)."""
    answers: list[calls.Answer] = []
    failed: list[str] = []
    again: list[str] = []
    futures = concurrency.run_concurrently(
        [functools.partial(chunk, text) for text in prompts], "judging"
    )
    for text, future in zip(prompts, futures, strict=True):
        try:
            answers.append(future.result())
        except calls.ModelUnavailable as error:
            failed.append(str(error))
            if failures.TIME_BOX not in str(error):
                again.append(text)
    return answers, failed, again


def _question(prompt: str, family: str, model: str) -> calls.Question:
    return calls.Question(f"judge{VERSION}\n{family}\n{model}\n{prompt}", prompt, "judge")


def asker(family: str, model: str, seconds: float | None = None) -> Asker:
    """The family's one-question function for the `judge` schema (`calls.asker`); time box
    `seconds`, else `TIMEOUT` (the second look passes its own)."""
    return calls.asker(family, "judge", seconds or TIMEOUT, model)
