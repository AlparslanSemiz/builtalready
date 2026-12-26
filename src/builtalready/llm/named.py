"""The model's name guesses with a live check: an `owner/name` that the frozen catalog lacks is read
on GitHub (`live_names`, batched, while the model's queries run). A confirmed repository that
passes the gate stands where the model named it, like a catalog hit, so a maintained fork is no
longer swapped for its dead namesake. Every other guess goes the old way
(`need_spec.resolve_names`: with the spec on, a wrong `owner/name` is tried by its bare name), but
one that GitHub does not have or the gate refuses is never taken from the fresh catalog by its
exact name. When the batched read is off (the exam, no `gh`), every guess goes the old way."""

from collections.abc import Sequence

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo
from builtalready.core.selection import ranking
from builtalready.infra import errors
from builtalready.infra.net import NotApplicable
from builtalready.llm import need_spec
from builtalready.sources.github import live_names
from builtalready.sources.github.live_names import Checked
from builtalready.sources.local import catalog_names


def unmatched(names: Sequence[str]) -> list[str]:
    """The `owner/name` guesses that the frozen catalog lacks (none without its file). A name only
    the fresh catalog holds is read live too: GitHub gives today's name, the fresh file may hold an
    older one."""
    try:
        return [
            name
            for name in names
            if is_repo(name) and not catalog_names.resolve_names([name], fresh=False)
        ]
    except NotApplicable:
        return []


def check(names: Sequence[str]) -> Checked:
    """Live check of the unmatched `owner/name` guesses; a failure checks nothing."""
    try:
        wanted = unmatched(names)
        return live_names.check(wanted) if wanted else live_names.NONE
    except errors.ERRORS:
        return live_names.NONE


def resolve(
    names: Sequence[str], groups: list[set[str]], loose: bool, checked: Checked
) -> list[Candidate]:
    """Candidates for the guesses in the model's order: an admitted guess as GitHub gave it, the
    others through the catalogs (`need_spec.resolve_names`); a missing or refused one only by its
    bare name with the spec on (the frozen catalog lacks its exact name). Each repository once;
    the rank share follows the order, as in the catalog lookup."""
    found, answered = [], {*checked.missing, *checked.refused}
    for name in names:
        if (candidate := checked.admitted.get(name.lower())) is not None:
            found.append({**candidate, "sources": []})
        elif loose or name.lower() not in answered:
            found += need_spec.resolve_names([name], groups, loose)
    unique: dict[str, Candidate] = {}
    for candidate in found:
        unique.setdefault(candidate["name"].lower(), candidate)
    return [
        {**candidate, "rrf": ranking.rrf(rank)} for rank, candidate in enumerate(unique.values(), 1)
    ]
