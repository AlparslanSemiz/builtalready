"""The license files of the shown tools whose license GitHub does not recognize (network)."""

import functools

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.judgment.github_facts import LICENSE_FILE
from builtalready.core.result import FIRST_ROWS, Result
from builtalready.core.texts import license_text
from builtalready.infra import concurrency, errors
from builtalready.sources import remote_search


def add(result: Result) -> None:
    """Name the license from its own file. One that cannot be read stays "unclear": that is what
    the row says already, so a failure is no gap in the result."""
    unclear = [
        row
        for row in result["candidates"][:FIRST_ROWS]
        if row.get("license") == "NOASSERTION" and candidate_rows.is_repo(row["name"])
    ]
    if not unclear:
        return
    jobs = [functools.partial(_read, row) for row in unclear]
    for row, job in zip(unclear, concurrency.run_concurrently(jobs), strict=True):
        try:
            text = job.result()
        except errors.ERRORS:
            continue
        if name := license_text.name_of(text):
            row["license"] = name + LICENSE_FILE
            _settle(result, row["name"])
        else:
            row["odd_license"] = license_text.has_own_terms(text)


def _settle(result: Result, name: str) -> None:
    """The judge warned of an unclear license before the file was read."""
    details = (result.get("judge") or {}).get("details") or {}
    if details.get("candidate") == name and "risks" in details:
        details["risks"] = [risk for risk in details["risks"] if risk != "unclear license"]


def _read(row: Candidate) -> str:
    return remote_search.read_github(f"repos/{row['name']}/license", raw=True)
