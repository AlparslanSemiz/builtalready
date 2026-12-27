"""After the order: what the READMEs of the tools that do the job say about the thing in the need
(`texts.need_words`). They were read for the package names and are taken from memory."""

import functools

from builtalready.core import candidate_rows
from builtalready.core.need import query_conditions
from builtalready.core.result import FIRST_ROWS, Result
from builtalready.core.texts import need_words
from builtalready.infra import concurrency, errors
from builtalready.sources.registries import package_claims


def add(result: Result, need: str) -> None:
    """Write `readme_line` or `not_named`, and `unsaid`, to the rows; one that cannot be read stays
    without. If no row names the thing, the need has other words for it or is in another language:
    no notes of the first two."""
    if query_conditions.is_non_english(need):  # the READMEs are English: the model's words
        need = next(iter(result.get("queries") or []), "")
    rows = [
        row
        for row in result["candidates"][:FIRST_ROWS]
        if row.get("match") == "yes" and candidate_rows.is_repo(row["name"])
    ]
    jobs = [functools.partial(package_claims.readme_of, row["name"]) for row in rows]
    found, unsaid = [], []
    for row, job in zip(rows, concurrency.run_concurrently(jobs), strict=True):
        try:
            readme = job.result()
        except errors.ERRORS:
            continue
        topics = " ".join(map(str, row.get("topics") or []))
        about = f"{row['name']} {row.get('description') or ''} {topics}"
        found.append((row, need_words.find(need, about, readme)))
        unsaid.append(need_words.unsaid(need, about, readme))
    for (row, _), absent in zip(found, need_words.only_here(unsaid), strict=True):
        if absent:
            row["unsaid"] = absent
    if all(named.missing for _, named in found):
        return
    for row, named in found:
        if named.line:
            row["readme_line"] = named.line
        if named.missing:
            row["not_named"] = named.missing
