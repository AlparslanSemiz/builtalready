"""Candidate rows from source answers and the cleaning of outside text (pure).

In this order: what a candidate is and how a GitHub answer becomes one, README text, `sanitize`
and escaping of everything that is printed, matching query words, merging rows of one repository.
No I/O: the network is in `sources/`, ranking in `selection/ranking.py`."""

import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from typing import Any, TypeGuard

from builtalready.core import releases

Candidate = dict[str, Any]  # a candidate row; its fields depend on the sources (JSON-like)
RepoResolver = Callable[[object], str | None]  # address → GitHub `owner/name` (from the I/O layer)
LIST_MAX = 6
DESCRIPTION_MAX = 350  # GitHub's limit for a repository description; other sources get the same
# repository name: no `..`, owner does not start with `.`, name is not a lone `.` (stays in the API)
REPO_NAME = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")
# a package name as a candidate's `name` shows it when there is no repository: npm may add a
# @scope/, a Go module path has more slashes (as `web_candidates.PACKAGE_NAME`); never `..`
PACKAGE_NAME = re.compile(r"(?!.*\.\.)@?[A-Za-z0-9][\w.-]*(?:/[\w.-]+)*")
PACKAGE_MAX = 100
GITHUB_LINK = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
LIST_ROW = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")
# Unicode categories control (Cc: C0, C1; ESC, CSI, OSC) and format (Cf: zero width, direction
# overrides and isolates, BOM, soft hyphen, Arabic letter mark) never reach output (`sanitize`):
# no invisible text, no direction tricks; a lone surrogate (Cs) cannot even be written as UTF-8.
# ZWNJ and ZWJ stay only between `SIDE_CATEGORY` chars.
DELETED_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})
JOINER = frozenset({"\u200c", "\u200d"})
SIDE_CATEGORY = ("L", "M", "So", "Sk")  # letter, mark (incl. VS16), emoji and skin tone (prefixes)
# table columns; "?" when unknown
METRICS = ("stars", "last_push", "last_release", "license", "usage", "open_issues", "owner",
           "scorecard")  # fmt: skip
FREE = re.compile(r"[\\|\[\]()<>`]")  # Markdown and HTML marks in free text


def is_repo(name: object) -> TypeGuard[str]:
    """Tell whether `name` is an `owner/name` safe to put in a GitHub API path (`REPO_NAME`)."""
    return isinstance(name, str) and bool(REPO_NAME.fullmatch(name))


def is_tool_name(name: object) -> TypeGuard[str]:
    """Tell whether `name` names a tool as a result lists it: `owner/name`, or a package name
    (`PACKAGE_NAME`, at most `PACKAGE_MAX` characters) when there is no repository."""
    return is_repo(name) or (
        isinstance(name, str) and len(name) <= PACKAGE_MAX and bool(PACKAGE_NAME.fullmatch(name))
    )


def candidate_from_repo(repo: dict[str, Any]) -> Candidate:
    """Build a candidate row from a GitHub repository object; missing fields stay "?" (a REST
    object has no release date, `github_batch.rest_shape` adds `latest_release_at`). A
    malformed `full_name` (with `..`, say) raises `ValueError`: this is the only way a repository
    name reaches an API path."""
    if not is_repo(name := repo.get("full_name")):
        raise ValueError("malformed repository name")
    topics = [topic for topic in _typed(repo.get("topics"), list, []) if isinstance(topic, str)]
    description = _typed(repo.get("description"), str, "")
    stars = repo.get("stargazers_count")
    link = repo.get("html_url")
    url = link if str(link).startswith("https://github.com/") else f"https://github.com/{name}"
    license_info = _typed(repo.get("license"), dict, {})
    return {
        "name": name,
        "url": url,
        "stars": stars if isinstance(stars, int) and not isinstance(stars, bool) else "?",
        "last_push": _day_text(repo.get("pushed_at")),
        "created": _day_text(repo.get("created_at")),
        "homepage": _typed(repo.get("homepage"), str, "") or "?",
        "license": _typed(license_info.get("spdx_id"), str, "") or "none",
        "open_issues": _typed(repo.get("open_issues_count"), int, "?"),
        "owner": _owner_text(repo),
        "scorecard": "?",
        "last_release": releases.later(repo.get("latest_release_at")),
        "github_release": releases.later(repo.get("latest_release_at")),
        "usage": "?",
        "sources": [],
        "language": _typed(repo.get("language"), str, ""),
        "archived": bool(repo.get("archived")),
        "text": " ".join([name, description, *topics]),
        "topics": topics,
        "description": description or "?",
    }


def _typed(value: object, kind: type, default: Any) -> Any:
    """Return a JSON field's value, or `default` if it has the wrong type."""
    return value if isinstance(value, kind) else default


def _day_text(timestamp: object) -> str:
    """The day of a GitHub timestamp ("2026-12-17"), or "?"."""
    return (_typed(timestamp, str, "") or "?")[:10]


def _owner_text(repo: dict[str, Any]) -> str:
    """The owner cell: organization, person or "?", marked if the repository is archived."""
    kind = _typed(repo.get("owner"), dict, {}).get("type")
    label = {"Organization": "organization", "User": "person"}.get(str(kind), "?")
    return label + (" · archived" if repo.get("archived") else "")


def repo_list(found: object) -> tuple[list[tuple[int, Candidate]], int]:
    """Return the repository objects of a GitHub page as (original rank, candidate) and the
    number of malformed items; a broken item drops only itself. Raise `TypeError` for a
    non-list."""
    if not isinstance(found, list):
        raise TypeError("not a list of items")
    good, broken = [], 0
    for rank, repo in enumerate(found, 1):
        try:
            good.append((rank, candidate_from_repo(repo)))
        except (ValueError, AttributeError, TypeError):
            broken += 1
    return good, broken


def _plain(text: str, code: bool) -> str:
    """Return Markdown without HTML, images, badges, link targets and marks (and without code
    blocks unless `code`); line breaks stay. The patterns use bounded quantifiers, so an unclosed
    sequence in untrusted input cannot take quadratic time."""
    image = r"!\[[^\[\]\n]{0,300}\]\([^()\s]{0,500}\)"
    fence = "" if code else r"```[^`]{0,2000}```|"
    text = re.sub(rf"{fence}<!--[^>]{{0,500}}-->|<[^<>]{{0,500}}>|{image}", " ", text)
    text = re.sub(r"\[([^\[\]\n]{0,300})\]\([^()\s]{0,500}\)", r"\1", text)
    return re.sub(r"[#*_`>|!]", " ", text)


def readme_intro(text: str, max_: int = 400) -> str:
    """Return the README's first plain text without code blocks (the input is cut first)."""
    return " ".join(_plain(text[: max_ * 20], code=False).split())[:max_]


def paragraphs(text: str, longest: int = 800) -> list[str]:
    """Return the README as plain paragraphs, code included (option lists stand there); a longer
    one is cut, at line ends if possible, into parts of about `longest` characters."""
    parts = []
    for block in re.split(r"\n\s*\n", _plain(text, code=True)):
        part = ""
        for line in _cut_lines(block, longest):
            if part and len(part) + len(line) > longest:
                parts.append(part)
                part = ""
            part = f"{part} {' '.join(line.split())}".strip()
        parts.append(part)
    return [part for part in parts if part]


def _cut_lines(block: str, longest: int) -> Iterator[str]:
    """The block's lines, a longer one in pieces of `longest` characters."""
    for line in block.splitlines():
        for start in range(0, len(line), longest):
            yield line[start : start + longest]


def empty_candidate(name: str, link: str) -> Candidate:
    """Build an empty candidate row with unknown (`?`) metrics."""
    return {"name": name, "url": link, **dict.fromkeys(METRICS, "?"), "sources": []}


def candidate_from_link(title: str, link: str) -> Candidate:
    """Build a repository candidate if the link is a GitHub repository with a valid name, else an
    empty candidate named by the title."""
    found = GITHUB_LINK.fullmatch(link)
    if found and REPO_NAME.fullmatch(found.group(1)):
        return empty_candidate(found.group(1), f"https://github.com/{found.group(1)}")
    return empty_candidate(title, link)


def _may_touch_joiner(text: str, i: int) -> bool:
    """Tell whether `text[i]` exists and may stand next to a ZWNJ or ZWJ."""
    return 0 <= i < len(text) and unicodedata.category(text[i]).startswith(SIDE_CATEGORY)


def well_formed(text: str) -> str:
    """Replace lone surrogates by `?`: JSON can carry them (`"\\ud800"`), UTF-8 cannot."""
    return text.encode("utf-8", "replace").decode()


def sanitize(text: object) -> str:
    """Clean outside text before output; the one shared filter for the table, JSON, exam report,
    errors and stderr. Tabs and line breaks (U+2028 and U+2029 too) become spaces; other
    characters in `DELETED_CATEGORIES` are dropped, so no terminal escape (such as an OSC 52
    clipboard write) or invisible format character is printed. Only ZWNJ and ZWJ stay, and only
    between letters, marks or emoji in the original text (family emoji, Persian spelling); safety
    comes first."""
    plain = re.sub(r"[\t\n\r\u2028\u2029]", " ", str(text))
    if plain.isascii() and plain.isprintable():
        return plain
    return "".join(
        char
        for i, char in enumerate(plain)
        if unicodedata.category(char) not in DELETED_CATEGORIES
        or (char in JOINER and _may_touch_joiner(plain, i - 1) and _may_touch_joiner(plain, i + 1))
    )


def cell(text: object) -> str:
    """Return a Markdown table cell or row: `sanitize` with `|` escaped."""
    return sanitize(text).replace("|", "\\|")


def free_text(text: object) -> str:
    """Free text of an outside source (name, description, quote): `sanitize` with `|`, backslash,
    `[ ] ( ) < >` and backticks escaped, so that it cannot be a link, image, HTML or code. `cell`
    leaves brackets alone in structured text such as the verdict line."""
    return FREE.sub(r"\\\g<0>", sanitize(text))


def sanitize_data(data: Any) -> Any:  # JSON-like data (dict, list, number, text)
    """Clean JSON output: every nested string, keys included, goes through `sanitize`."""
    if isinstance(data, str):
        return sanitize(data)
    if isinstance(data, dict):
        return {sanitize(key): sanitize_data(value) for key, value in data.items()}
    if isinstance(data, list | tuple):
        return [sanitize_data(value) for value in data]
    return data


def counted(number: int, noun: str) -> str:
    """Return "1 list", "2 lists"."""
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def small(text: str) -> str:
    """Lower-case for search: the Turkish capital dotted I (U+0130) becomes a plain i. Python's
    `lower` adds a combining dot (U+0307) that the word pattern splits off ('Izmir' would become
    'zmir'), so the dot is dropped. I is not mapped to the dotless i (English queries would
    break)."""
    return text.lower().replace("\u0307", "")


def words(query: str) -> list[str]:
    """Return the query's words of three or more letters, unique and in order, or the query
    itself if there are none."""
    long_words = [word for word in re.findall(r"\w+", small(query)) if len(word) >= 3]
    return list(dict.fromkeys(long_words)) or [small(query).strip()]


SUFFIX = re.compile(r"(?:ies|es|s|y|ing|ers|er)$")  # rough root: vulnerability ~ vulnerabilities
ROOT_MIN = 4  # a shorter root matches wrongly: string → str (streaming), water → wat (watch)


def root(word: str) -> str:
    """Return the word's rough root: merges → merg. A root has at least `ROOT_MIN` letters (five
    when y drops: proxy → prox would match proximity); ss, us and is are not plurals (class →
    clas would match clash)."""
    suffix = SUFFIX.search(word)
    if not suffix or word.endswith(("ss", "us", "is")):
        return word
    root_length = len(word) - len(suffix.group())
    return word[: suffix.start()] if root_length >= ROOT_MIN + (suffix.group() == "y") else word


def matched(terms: Iterable[str], text: str) -> int:
    """Count the query words whose root starts a word in the text: hook in hooks, code in
    qr-code, vulnerability in vulnerabilities."""
    return sum(bool(re.search(rf"\b{re.escape(root(term))}", small(text))) for term in terms)


def search_list(text: str, query: str) -> list[Candidate]:
    """Return the rows of an awesome README with a query word in the title, best match first."""
    query_words, scored = words(query), []
    threshold = (len(query_words) + 1) // 2  # at least half the words in title or description
    for row in text.splitlines():
        found = LIST_ROW.match(row)
        if not found or found.group(1).startswith("!"):
            continue
        title, link, description = found.groups()
        in_title = matched(query_words, title)
        in_row = matched(query_words, f"{title} {description}")
        if in_title and in_row >= threshold:
            scored.append((in_title * 2 + in_row, title, link, description))
    scored.sort(key=lambda entry: -entry[0])
    return [
        candidate_from_link(title, link)
        | {"description": description.strip(" -\u2013\u2014:") or "?"}
        for _, title, link, description in scored[:LIST_MAX]
    ]


def merge_texts(kept: Candidate, other: Candidate) -> None:
    """Add another source's text (for relevance: "tmux source code" + "Terminal multiplexer") and
    merge the package manager lists."""
    if other.get("text") and other["text"] not in (kept.get("text") or ""):
        kept["text"] = f"{kept.get('text') or ''} {other['text']}".strip()
    for package in other.get("packaged_in", []):
        if package not in kept.setdefault("packaged_in", []):
            kept["packaged_in"].append(package)


def fill(kept: Candidate, other: Candidate) -> None:
    """Replace "?" or None with known values from the same candidate's row in another source;
    GitHub's release date of the other row follows the release rule (`releases.from_github`)."""
    for field, value in other.items():
        if field == "github_release":
            releases.from_github(kept, value)
        elif kept.get(field, "?") in ("?", None) and value not in ("?", None):
            kept[field] = value


def add_candidates(candidates: dict[str, Candidate], new: Iterable[Candidate], source: str) -> None:
    """Add candidates, one row per repository (case-insensitive): sources merge, known values
    replace "?", texts and package lists merge."""
    for candidate in new:
        kept = candidates.setdefault(candidate["name"].lower(), candidate)
        if kept is not candidate and "rrf" in candidate:
            kept["rrf"] = kept.get("rrf", 0.0) + candidate["rrf"]  # source ranks add up
        fill(kept, candidate)
        if kept is not candidate:
            merge_texts(kept, candidate)
        label = f"{source} ({candidate['hn']})" if "hn" in candidate else source
        if label not in kept["sources"]:
            kept["sources"].append(label)
