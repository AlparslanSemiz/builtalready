"""Arms and counters of the exam (`builtalready --exam`).

With the model on, a sentence question is also measured against two baselines, so the gain of the
model path can be told from what the model already knows. `sentence-names` has no search pipeline:
it takes the model's name guesses in the order the local catalog resolves them. `sentence-query`
has the name guesses off: it fuses the original list with the lists of the model's queries by RRF,
the same way as `llm.expansion.expand`. The model suggestion is asked once per question
(`--fresh-model` skips the cache) and counted as fresh or from the cache, with its family
(`model_answer["family"]`).

Network and model calls are counted with a Python audit hook (`sys.addaudithook`: `urllib.Request`
for HTTPS, the model CLIs Codex and Claude, other processes such as the GitHub CLI). The tool
itself does not change."""

import contextlib
import copy
import functools
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import PurePath
from typing import Any

from builtalready.core.selection import ranking
from builtalready.core.view import render
from builtalready.eval.rules import BASELINE, ORACLE, WEB, model_enabled
from builtalready.infra import concurrency
from builtalready.infra.net import NotApplicable
from builtalready.llm import expansion, need_spec
from builtalready.sources import remote_search
from builtalready.sources.local import hub_index

# (query, model on or off, a prepared suggestion or the caller's spec) → `pipeline.scan` result
Scan = Callable[[str, expansion.Model], dict[str, Any]]
LOCK = threading.Lock()
MODEL_CLI, WRAPPER = {"codex", "claude"}, {"sandbox-exec", "bwrap"}  # WRAPPER: sandbox launchers
STATE: dict[str, Any] = {"counter": None, "hook": False}  # the open counter; the hook is set once


def _hook(event: str, args: tuple[Any, ...]) -> None:
    """Count an audit event: an HTTPS request or a process start."""
    if (counter := STATE["counter"]) is None or event not in ("urllib.Request", "subprocess.Popen"):
        return
    key = "https" if event == "urllib.Request" else _process_kind(args[1])
    with LOCK:
        counter[key] += 1


def _process_kind(argv: object) -> str:
    """Tell a model CLI ("model": Codex or Claude, also inside a sandbox launcher) from any other
    process ("process": on the scan path only the GitHub CLI)."""
    command = [str(arg) for arg in argv] if isinstance(argv, list | tuple) else [str(argv)]
    names = [PurePath(arg).name for arg in command] or [""]
    wrapped = names[0] in WRAPPER and MODEL_CLI & set(names)  # a model CLI inside the launcher
    return "model" if names[0] in MODEL_CLI or wrapped else "process"


@contextlib.contextmanager
def call_counter() -> Iterator[dict[str, int]]:
    """Count HTTPS requests, model processes and other processes (GitHub CLI) inside the block,
    also those of concurrent threads."""
    if not STATE["hook"]:
        sys.addaudithook(_hook)  # cannot be removed: it does nothing while no counter is open
        STATE["hook"] = True
    STATE["counter"] = counter = {"https": 0, "process": 0, "model": 0}
    try:
        yield counter
    finally:
        STATE["counter"] = None


class Meter:
    """Result of a question on an arm.

    The scan result and the model suggestion are taken once per run (`forget` drops them for a
    remeasurement). A text that does not go to the model (one word) is scanned once for both
    arms."""

    def __init__(self, scan: Scan, counter: dict[str, int], fresh: bool = False) -> None:
        self.scan, self.counter, self.fresh = scan, counter, fresh
        self.scans: dict[tuple[str, bool | str], dict[str, Any]] = {}  # by text and model or web
        self.with_model: dict[str, dict[str, Any]] = {}  # last result with the model (kept)
        self.suggestions: dict[str, dict[str, Any] | str] = {}  # a suggestion or the failure reason
        self.model_answer: dict[str, Any] = {"fresh": 0, "cache": 0, "failed": 0, "family": {}}
        self.oracle_scans: dict[tuple[str, str], dict[str, Any]] = {}  # oracle arm (kept)

    def result(self, mode: str, text: str, spec: dict[str, Any] | str | None = None) -> dict:
        """Return the result of an arm (the format of `pipeline.scan`).

        The arms with the model (product and baselines) differ only for a text that opens the
        model path, and they share one suggestion (one model call per question). If the model
        failed, the arm returns no candidates and a `model` note. The oracle arm sends the
        question's human-written spec through the caller's spec path (with its own model call)."""
        if mode == ORACLE and spec is not None:
            return self._oracle(text, spec)
        if not (expansion.needs_model(text) and model_enabled(mode)):
            return self._scan(text, False)
        suggestion = self._suggestion(text)
        if isinstance(suggestion, str):
            empty = _empty({}) | {"model": suggestion}
            if mode not in BASELINE:  # product arm: the model state is counted
                self.with_model[text] = empty
            return empty
        if mode == WEB:
            return self._web(text, suggestion)
        if mode not in BASELINE:
            return self._scan(text, True, suggestion)
        only = self._only_name if mode == "sentence-names" else self._only_query
        return only(text, suggestion)

    def model_results(self) -> list[dict[str, Any]]:
        """Return the last results of the sentences scanned with the model on (was it used?)."""
        return list(self.with_model.values())

    def forget(self, text: str) -> None:
        """Drop the scan results of a text (every arm), its failed suggestion and the results of
        the suggested queries."""
        suggestion = self.suggestions.get(text)
        queries = suggestion["queries"] if isinstance(suggestion, dict) else []
        if isinstance(suggestion, str):
            del self.suggestions[text]
        for key in [pair for pair in self.scans if pair[0] in (text, *queries)]:
            del self.scans[key]
        for key in [pair for pair in self.oracle_scans if pair[0] == text]:
            del self.oracle_scans[key]

    def _scan(
        self, text: str, model_on: bool, suggestion: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if (text, model_on) not in self.scans:
            model = suggestion if model_on and suggestion else model_on
            self.scans[(text, model_on)] = self.scan(text, model)
            if model_on:
                self.with_model[text] = self.scans[(text, model_on)]
        return self.scans[(text, model_on)]

    def _web(self, text: str, suggestion: dict[str, Any]) -> dict[str, Any]:
        """Full product plus web, same suggestion; family `BUILTALREADY_WEB` or auto."""
        if (text, WEB) not in self.scans:
            plan = expansion.ModelPlan(suggestion, None, False, "auto")
            self.scans[(text, WEB)] = self.scan(text, plan)
        return self.scans[(text, WEB)]

    def _oracle(self, text: str, spec: dict[str, Any] | str) -> dict[str, Any]:
        if isinstance(spec, str):  # malformed spec (`exam_file._specs`): unmeasured
            return _empty({"spec": spec})
        key = (text, repr(sorted(spec.items())))
        if key not in self.oracle_scans:
            self.oracle_scans[key] = self.scan(text, expansion.ModelPlan(None, spec, False))
        return self.oracle_scans[key]

    def _suggestion(self, text: str) -> dict[str, Any] | str:
        if text not in self.suggestions:
            before = self.counter["model"]
            try:
                answer = expansion.suggest(text, fresh=self.fresh)
                self.suggestions[text] = answer.data
                self.model_answer["fresh" if self.counter["model"] > before else "cache"] += 1
                family = self.model_answer["family"]
                family[answer.family] = family.get(answer.family, 0) + 1
            except expansion.ModelUnavailable as error:
                self.suggestions[text] = f"model unavailable: {error}"
                self.model_answer["failed"] += 1
        return self.suggestions[text]

    def _only_name(self, text: str, suggestion: dict[str, Any]) -> dict[str, Any]:
        """No search pipeline: the name guesses in the order the catalog resolves them (the same
        resolution as the product)."""
        dictionary = remote_search.dictionary()
        groups = [
            group
            for query in (text, *suggestion["queries"])
            for group in ranking.term_groups(query, dictionary)
        ]
        try:
            names = need_spec.resolve_names(suggestion["names"], groups, "must" in suggestion)
        except NotApplicable as error:  # no catalog: the baseline is unmeasured
            return _empty({"catalog": str(error)[:120]})
        return _empty({}) | {"candidates": names, "sources_checked": ["model-name"]}

    def _only_query(self, text: str, suggestion: dict[str, Any]) -> dict[str, Any]:
        """Name guesses off: the original list (half a vote) and the lists of the model's queries,
        fused with RRF."""
        jobs = [functools.partial(self._scan, query, False) for query in suggestion["queries"]]
        extras = [copy.deepcopy(extra.result()) for extra in concurrency.run_concurrently(jobs)]
        result = copy.deepcopy(self._scan(text, False))
        render.merge(result, extras)
        result["candidates"] = ranking.fuse(
            result["candidates"], [extra["candidates"] for extra in extras], []
        )
        render.drop_not_found(result)  # the same filter as the product (`expansion.expand`)
        return result


def _empty(unavailable: dict[str, str]) -> dict[str, Any]:
    return {
        "candidates": [],
        "unavailable": unavailable,
        "sources_checked": [],
        "not_applicable": {},
        "model": "",
    }


def index_scan(query: str, _model: object = None) -> dict[str, Any]:
    """The `--index-only` channel of the exam: only the candidate list of the index (no network, no
    model) in the result shape the exam expects. A missing or broken file makes the channel
    unavailable (unmeasurable)."""
    result = _empty({})
    try:
        result["candidates"] = hub_index.candidate_list(query)
        result["sources_checked"].append("hub-index")
    except NotApplicable as error:
        result["unavailable"]["hub-index"] = str(error)[:120]
    return result
