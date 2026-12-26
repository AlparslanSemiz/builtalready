"""The language filter of a search (pure): which GitHub languages a language word keeps.

A library for JavaScript users is often written in TypeScript, so `javascript` keeps TypeScript
repositories too. Only in this direction: a query for `typescript` keeps TypeScript alone
(measured on 167 recorded query variants with a language filter: one direction gained 5
accepted tools in the local lists and lost none; both directions lost 6). The filter decides
what is searched, not whether a condition "written in JavaScript" is met (`github_facts`)."""

ALSO_KEPT = {"javascript": ("typescript",)}


def kept(language: str) -> list[str]:
    """The GitHub languages (lower case) that the filter for `language` keeps, `language` first."""
    return [language, *ALSO_KEPT.get(language, ())]


def github_qualifier(language: str | None) -> str:
    """The GitHub search qualifiers of the filter, each with a leading space (GitHub reads
    several `language:` qualifiers as OR); empty without a filter."""
    return "".join(f" language:{name}" for name in kept(language)) if language else ""
