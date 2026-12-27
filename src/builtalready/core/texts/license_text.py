"""Which license is this file? (pure) For the files that GitHub calls NOASSERTION: it wants the
exact text, and an added copyright line, a short notice or a newer license is enough to miss it."""

import re

HEAD = 1500  # characters: where a license says its name
READ = 60_000  # characters searched for a second license
# not open source: they forbid some uses, most often to offer the tool as a service
RESTRICTED = {
    "Fair Core License": r"fair core license",
    "BUSL-1.1": r"business source license",
    "SSPL-1.0": r"server side public license",
    "Elastic-2.0": r"elastic license(?: 2\.0|,? version 2)",
    "Functional Source License": r"functional source license",
    "PolyForm": r"polyform [a-z-]+(?: [a-z-]+)? license",
    "Commons Clause": r"commons clause",
    "Sustainable Use License": r"sustainable use license",
}
OPEN = {
    "WTFPL": r"do what the fuck you want to public license",
    "AGPL-3.0": r"gnu affero general public license",
    "LGPL": r"gnu (?:lesser|library) general public license",
    "GPL": r"gnu general public license",
    "Apache-2.0": r"apache license,?\s+version 2\.0|apache license\s+version 2\.0",
    "MPL-2.0": r"mozilla public license,?\s+(?:version|v\.) 2\.0",
    "MIT": r"permission is hereby granted, free of charge, to any person obtaining a copy",
    "ISC": r"permission to use, copy, modify, and/or distribute this software",
    "BSD-3-Clause": r"neither the name of",
}
PARTS = re.compile(
    r"portions of this (?:software|repository) are licensed"
    r"|(?:content|files?|code|software)[^.]{0,80}(?:under|in|resides?)[^.]{0,40}\bee/"
    r"|\bparts? of this (?:work|project|repository|software)[^.]{0,120}licen[cs]ed"
    r"|dual[- ]licen[cs]ed|licensed under (?:multiple|several)"
)
SEVERAL = "several licenses, see its LICENSE"


def _found(names: dict[str, str], text: str) -> list[str]:
    return [name for name, pattern in names.items() if re.search(pattern, text)]


def name_of(text: str) -> str:
    """The license of a file: one name, `SEVERAL` if it gives parts of the repository different
    ones, or "" if it is not clear. A restricted license counts only where the file starts; of the
    open ones exactly one may stand in the whole text (GPL files name the LGPL at their end, so
    "GPL" is left unclear: its version is not certain either)."""
    whole = " ".join(text[:READ].casefold().split())
    head = whole[:HEAD]
    if PARTS.search(head):
        return SEVERAL
    if restricted := _found(RESTRICTED, head):
        return restricted[0]
    found = _found(OPEN, whole)
    if "AGPL-3.0" in _found(OPEN, head) and set(found) == {"AGPL-3.0", "GPL"}:
        return "AGPL-3.0"  # its own text names the GPL, which it may be linked with
    return found[0] if len(found) == 1 and found[0] not in {"GPL", "LGPL"} else ""


OWN_TERMS = re.compile(
    r"\bLicenseRef-|\bexcluded part(?:y|ies)\b|\bexcept any\b|\bnon-?commercial\b", re.IGNORECASE
)


def has_own_terms(text: str) -> bool:
    """Does the file exclude somebody or some use (fastapi-limiter)? Most files that GitHub does not
    recognize are usual ones with a sentence more (joi, mypy, tqdm)."""
    return OWN_TERMS.search(text) is not None
