"""The result as a short list for a person at a terminal (pure); `render` has the Markdown table.

Same result, same order: per candidate the name with stars, license and last push, what it does,
and its use, last release and packages; then only what applies: warnings, the judge's label,
your registry's status, an address other than `https://github.com/<name>`. Only descriptions are
cut; long texts wrap, names and addresses stay whole. The caller gives width and colour."""

import re
import unicodedata
from collections.abc import Mapping
from typing import NamedTuple

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_tool_name
from builtalready.core.install import ownership
from builtalready.core.judgment.summary import coverage_line, eliminated_line, summary_lines
from builtalready.core.need import defaults
from builtalready.core.need.spec_rules import assumptions_line
from builtalready.core.output_types import Web
from builtalready.core.result import (
    FIRST_ROWS,
    Result,
    count_line,
    listed,
    model_answered,
    reasons_of,
)
from builtalready.core.safe_text import sanitize
from builtalready.core.view import brief, render

INDENT = "    "
# the columns of the table that the list shows too (`_key_facts`, `_more`)
LISTED = {"stars", "last_push", "last_release", "license", "usage"}
LONG_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+")
FEW_DIGITS = 10  # below it one decimal: 3.6M, 44M
IN_FULL = 5  # rows with everything; the later ones in two lines
NARROW = 60  # columns: below this, line 1 of a candidate is split
NARROWEST = 40  # columns: a narrower terminal is laid out as if it were this wide
BOLD, YELLOW = "1", "33"  # ANSI codes
ESCAPED = re.compile(r"\\([\\|\[\]()<>`])")  # what `safe_text.free_text` and `cell` add
GROUPS = {  # `match` of the relevance check; it does not look at every candidate
    "yes": "Does the job, by its name and description:",
    "part": "Does a part of it:",
}
WITH_CONDITIONS = {  # the need states conditions that nobody checked
    "yes": "May do the job (what is not checked stands above):",
    "part": "May do a part of it:",
}
OTHERS = "Does not fit, or not checked:"
UNKNOWN = "?: not checked, or the source does not say"
LICENSES = {"?": "license ?", "none": "license none", "NOASSERTION": "license unclear"}


class Screen(NamedTuple):
    """How wide the terminal is (cells) and whether it shows colour."""

    width: int
    colour: bool = False


def cells(text: str) -> int:
    """Return the columns a text takes: wide characters 2, marks and joiners 0."""
    following = f"{text[1:]} "
    return sum(_char_cells(char, after) for char, after in zip(text, following, strict=False))


def _char_cells(char: str, after: str) -> int:
    """The columns of one character. The mark U+FE0F after it turns it into an emoji, which is
    wide."""
    if unicodedata.category(char) in {"Mn", "Me", "Cf"}:
        return 0
    is_wide = after == "\ufe0f" or unicodedata.east_asian_width(char) in {"W", "F"}
    return 2 if is_wide else 1


def _cut(text: str, width: int) -> str:
    if cells(text) <= width:
        return text
    while text and cells(text) >= width:
        text = text[:-1]
    return text.rstrip() + "…" if width > 0 else ""


def _pieces(word: str, room: int) -> list[str]:
    """Split a word wider than a row (Chinese has no spaces); an address or a name stays whole."""
    bare = word.strip("(),")
    named = bare.isascii() and ("/" in bare or is_tool_name(bare))
    if cells(word) <= room or named or "://" in word:
        return [word]
    pieces = [""]
    for char in word:
        if cells(pieces[-1] + char) > room:
            pieces.append("")
        pieces[-1] += char
    return pieces


def _wrap(text: str, width: int, indent: str = "", mark: str = "") -> list[str]:
    """Break between words; later lines stand under the text after `mark`. `textwrap` would count
    characters, not columns."""
    room = width - len(indent + mark)
    first, *words = [piece for word in text.split() for piece in _pieces(word, room)] or [""]
    rows = [indent + mark + first]
    for word in words:
        if cells(rows[-1]) + 1 + cells(word) <= width:
            rows[-1] += f" {word}"
        else:
            rows.append(indent + " " * len(mark) + word)
    return rows


def _paint(text: str, code: str, screen: Screen) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if screen.colour else text


def _plain(markdown: str) -> str:
    """Take the Markdown escapes out of a line that the table uses too."""
    return ESCAPED.sub(r"\1", markdown)


def _address(item: Mapping[str, object]) -> str:
    """The address, unless the name already says it."""
    return "" if item["url"] == f"https://github.com/{item['name']}" else sanitize(item["url"])


def _named(item: Mapping[str, object]) -> str:
    address = _address(item)
    return sanitize(item["name"]) + (f" ({address})" if address else "")


def _key_facts(candidate: Candidate) -> str:
    stars, push, license_ = (candidate.get(key, "?") for key in ("stars", "last_push", "license"))
    shown = f"★ {stars:,}" if isinstance(stars, int) else f"stars {stars}"
    pushed = "push ?" if push == "?" else f"pushed {push}"
    language = candidate.get("language")
    facts = [shown, *([language] if language else []), LICENSES.get(license_, license_), pushed]
    return sanitize(" · ".join(map(str, facts)))


def short_numbers(text: str) -> str:
    """ "3,559,974/month" as "3.6M/month": a list is compared, not added up."""
    return LONG_NUMBER.sub(lambda found: _short_number(int(found[0].replace(",", ""))), text)


def _short_number(number: int) -> str:
    for size, letter in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if number >= size:
            value = number / size
            return f"{value:.1f}{letter}" if value < FEW_DIGITS else f"{value:.0f}{letter}"
    return str(number)


def _usage(candidate: Candidate) -> str:
    """Downloads, dependents and lists; empty when nothing is known."""
    usage = sanitize(render.metric(candidate, "usage"))
    usage = brief.NO_DEPENDENTS.sub("", usage)
    return "" if usage == "?" else short_numbers(usage.removeprefix("? · "))


def _more(candidate: Candidate, facts: list[str], packages: list[str], width: int) -> list[str]:
    """Use and last release, then what to install on a line of its own: it is what most look for."""
    release = candidate.get("last_release", "?")
    released = "" if release == "?" else f"released {release}"
    use = sanitize(" · ".join(filter(None, [_usage(candidate), released, *facts])))
    install = _plain(" · ".join(packages))
    return [row for line in (use, install) if line for row in _wrap(line, width, INDENT)]


def _shortened(text: str, width: int) -> list[str]:
    """At most two lines: the end of a description often says what it runs on."""
    first, *rest = _wrap(text, width, INDENT)
    second = " ".join(row.strip() for row in rest)
    return [first] + ([INDENT + _cut(second, width - len(INDENT))] if second else [])


def _block(rank: int, candidate: Candidate, column: int, screen: Screen) -> list[str]:
    """The lines of one candidate; `column` is where the facts of line 1 start if they fit."""
    width, start, name = screen.width, f"{rank:>2}  ", sanitize(candidate["name"])
    facts, used = _key_facts(candidate), len(start) + cells(name)
    gap = max(2, min(column, width - cells(facts)) - used)
    rows = [start + _paint(name, BOLD, screen)]
    if width < NARROW or used + gap + cells(facts) > width:
        rows += _wrap(facts, width, INDENT)
    else:
        rows[0] += " " * gap + facts
    description = " ".join(sanitize(candidate.get("description") or "?").split())
    description = "description ?" if description in {"", "?"} else description
    rows += _shortened(description, width)
    more, warnings = quality.split_notes(candidate)
    names = ownership.plain_names(candidate)
    rows += _more(candidate, more, names, width)
    if warnings:
        marked = _wrap(sanitize(", ".join(warnings)), width, INDENT, "! ")
        rows += [_paint(row, YELLOW, screen) for row in marked]
    for label, field in (("judge", "judge"), ("in the registry", "in_registry")):
        if value := candidate.get(field):
            rows += _wrap(f"{label}: {sanitize(value)}", width, INDENT)
    return rows + ([INDENT + address] if (address := _address(candidate)) else [])


def _short_block(rank: int, candidate: Candidate, column: int, screen: Screen) -> list[str]:
    """A later candidate: line 1 as in `_block`, then one line with its description, its use if
    there is room, and its warnings."""
    whole = _block(rank, candidate, column, screen)
    head = next(at for at, row in enumerate(whole) if at and row.startswith(INDENT))
    use = _usage(candidate).split(" · ")[0]
    said = " ".join(sanitize(candidate.get("description") or "?").split())
    room = screen.width - len(INDENT) - (cells(use) + 3 if use else 0)
    rows = [*whole[:head], INDENT + (f"{use} · " if use else "") + _cut(said, room)]
    if warnings := quality.split_notes(candidate)[1]:
        marked = _cut(sanitize(", ".join(warnings)), screen.width - len(INDENT) - 2)
        rows.append(_paint(f"{INDENT}! {marked}", YELLOW, screen))
    return rows + ([INDENT + address] if (address := _address(candidate)) else [])


def _is_shortened(result: Result, candidates: list[Candidate]) -> bool:
    """Are the rows after `IN_FULL` short? Not with `--all`, and not after a verdict."""
    return len(candidates) <= FIRST_ROWS and "judge" not in result


def _list(result: Result, candidates: list[Candidate], screen: Screen) -> list[str]:
    """The candidates, after a relevance check under a heading per group. A judged result has the
    judge's order and labels instead."""
    column = max((cells(sanitize(item["name"])) for item in candidates), default=0) + 6
    grouped = "judge" not in result and any("match" in item for item in result["candidates"])
    groups = WITH_CONDITIONS if render.unchecked_line(result) else GROUPS
    rows, group, shortened = [], "", _is_shortened(result, candidates)
    for rank, candidate in enumerate(candidates, 1):
        heading = groups.get(candidate.get("match", ""), OTHERS)
        if grouped and heading != group:
            rows.append(_paint(heading, BOLD, screen))
            group = heading
        if rank == IN_FULL + 1 and shortened:
            rows.append(_paint("More, in short:", BOLD, screen))
        block = _short_block if rank > IN_FULL and shortened else _block
        rows += block(rank, candidate, column, screen)
    return rows or ["(no candidates)"]


def _above(result: Result, width: int) -> list[str]:
    """What stands above the list: the query, your registry, conditions, verdict and quotes."""
    rows = _wrap(f"Query: {sanitize(result['query'])}", width)
    for notice in (render.unchecked_line(result), *render.hints(result)):
        rows += _wrap(notice, width) if notice else []
    for entry in result["registry_matches"]:
        text = (
            f"{render.registry_heading(result)}: {entry['status']}: {_named(entry)} {entry['note']}"
        )
        rows += _wrap(sanitize(text), width)
    if "judge" not in result:
        rows += _start(result, width)
    lines = [defaults.line(result["defaults"])] if "defaults" in result else []
    lines.append(assumptions_line(result.get("assumptions") or []))
    for line in filter(None, lines):
        rows += _wrap(sanitize(line), width)
    for line in summary_lines(result["judge"]) if "judge" in result else []:
        mark = "- " if line.startswith("- ") else ""
        rows += _wrap(sanitize(_plain(line.removeprefix(mark))), width, mark=mark)
    rows += _start(result, width) if "judge" in result else []
    for line in filter(None, render.evidence_lines(result)):
        mark = "- " if line.startswith("- ") else ""
        rows += _wrap(_plain(line.removeprefix(mark)), width, mark=mark)
    return [*rows, ""]


def _start(result: Result, width: int) -> list[str]:
    """Where to start (`brief`), as a block of its own."""
    lines = [*brief.lines(result), *filter(None, [brief.named_in_need(result)])]
    if "judge" not in result and lines:
        lines = ["", *lines]
    rows = []
    for line in lines:
        mark = "- " if line.startswith("- ") else ""
        rows += _wrap(short_numbers(sanitize(_plain(line.removeprefix(mark)))), width, mark=mark)
    return rows


def _again(result: Result, shown: int) -> str:
    """The first pick once more: a long list has moved it off the screen."""
    found = brief.start(result) if shown > IN_FULL else None
    command = f" · {found['install']}" if found and "install" in found else ""
    return f"Start here: {found['name']}{command}" if found else ""


def _web(web: Web, width: int) -> list[str]:
    title = f"Candidates from the web ({sanitize(web['note'])})"
    candidates = web.get("candidates")
    if not candidates:
        return ["", *_wrap(f"{title}: no verified candidate", width)]
    rows = ["", *_wrap(f"{title}, the model's words (unverified):", width)]
    for item in candidates:
        parts = [
            item["name"],
            *item["urls"][:1],
            item.get("reason"),
            ", ".join(item.get("flag", [])),
        ]
        rows += _wrap(sanitize(" · ".join(filter(None, parts))), width, mark="- ")
    return rows


def _below(result: Result, shown: int, width: int) -> list[str]:
    """What stands below the list: names that are not candidates, then what was not looked at."""
    total = len(result["candidates"])
    count = count_line(shown, total, FIRST_ROWS)
    more = [head for field, head in render.METRIC_COLUMNS.items() if field not in LISTED]
    hint = f"--table: also {', '.join(more)} and sources"
    rows = ["", *_wrap(" · ".join(filter(None, (count, hint))), width)]
    if unverified := render.unverified(result):
        rows += _wrap(render.UNVERIFIED.strip() + " " + ", ".join(map(_named, unverified)), width)
    if names := render.unresolved(result):
        rows += _wrap(render.UNRESOLVED.strip() + " " + sanitize(", ".join(names)), width)
    rows += _web(result["web"], width) if "web" in result else []
    families = render.models(result)
    # "off" stands above the list already
    is_off = (state := result.get("model_state")) is not None and state.outcome == "off"
    is_known = model_answered(result) or render.not_asked_line(result) or is_off
    lines = [
        *render.unavailable_lines(result),
        eliminated_line(result) if "judge" in result else "",
        coverage_line(result["judge"]) if "judge" in result else "",
        "" if is_known else result.get("model"),
        _plain(render.readers_line(families)) if families else "",
    ]
    return [*rows, "", *(row for line in lines if line for row in _wrap(sanitize(line), width))]


DATA = "Data: OSSInsight, ecosyste.ms, Stack Exchange, tldr-pages, Debian, GitHub (see --table)"
UNCONFIRMED = (
    "NOT confirmed: no proof found that this package belongs to the repository (often its registry "
    "page just names none); compare it with the project's own install instructions"
)


def view(result: Result, attributions: list[str], screen: Screen, everything: bool = False) -> str:
    """Return the list (first `FIRST_ROWS` candidates, all with `everything`). An incomplete result
    says so in the first and, because the first may have scrolled away, in the last line."""
    screen = screen._replace(width=max(screen.width, NARROWEST))
    reasons = sanitize("; ".join(reasons_of(result)))
    warning = _wrap(f"INCOMPLETE RESULT: {reasons}", screen.width) if reasons else []
    warning = [_paint(row, YELLOW, screen) for row in warning]
    candidates = (
        result["candidates"]
        if everything
        else listed(result["candidates"], FIRST_ROWS, "judge" in result)
    )
    rows = [*warning, *_above(result, screen.width), *_list(result, candidates, screen)]
    rows += _below(result, len(candidates), screen.width)
    in_full = candidates[:IN_FULL] if _is_shortened(result, candidates) else candidates
    doubtful = [
        package["name"]
        for row in in_full
        for package in row.get("packages") or []
        if not package["confirmed_by"]
    ]
    if doubtful:
        named = ", ".join(dict.fromkeys(doubtful))
        rows += _wrap(sanitize(f"{UNCONFIRMED} ({named})"), screen.width)
    unknown = any("?" in _key_facts(item) + _usage(item) for item in candidates)
    for line in [*([UNKNOWN] if unknown else []), *([DATA] if attributions else [])]:
        rows += _wrap(sanitize(line), screen.width)
    again = _again(result, len(candidates))
    return "\n".join([*rows, *([_paint(again, BOLD, screen)] if again else []), *warning])
