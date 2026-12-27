"""A warning in a search without a verdict: the tool's license is known and contradicts a condition
(pure). It counts what somebody gave as a condition (`--must`, `--must-not`, a configuration file)
and a clause of the need that speaks of nothing else: ", MIT license"."""

import re

from builtalready.core.candidate import Candidate
from builtalready.core.judgment.github_facts import license_state
from builtalready.core.result import Result

NOTE = "license {} contradicts your license condition"


def add(result: Result) -> None:
    """Add `NOTE` to the quality notes of each such candidate, after the ranking: the order stays.
    With a verdict nothing is added, the judge has eliminated these tools."""
    if (result.get("judge") or {}).get("verdict"):
        return
    conditions = _given(result)
    for candidate in result["candidates"]:
        license_ = candidate.get("license")
        if any(license_state(text, kind, license_) == "violated" for kind, text in conditions):
            notes = (candidate.get("quality_notes"), NOTE.format(license_))
            candidate["quality_notes"] = ", ".join(filter(None, notes))


def contradicts(candidate: Candidate) -> bool:
    """Did `add` warn of the license?"""
    return NOTE.split("{}")[1] in str(candidate.get("quality_notes") or "")


def _given(result: Result) -> list[tuple[str, str]]:
    """The conditions (kind, text) of the spec and of the configuration files, without those that
    the model only assumed."""
    found = []
    if spec := result.get("spec"):
        for kind, stated in (("must", spec["must"]), ("must_not", spec["must_not"])):
            found += [(kind, entry["text"]) for entry in stated if entry["origin"] == "stated"]
    clauses = re.split(r"[,;]\s*", result.get("query", ""))[1:]
    found += [("must", clause) for clause in clauses]  # `license_state` ignores other clauses
    if defaults := result.get("defaults"):
        found += [(entry["kind"], entry["text"]) for entry in defaults["conditions"]]
    return found
