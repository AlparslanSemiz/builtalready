"""Candidate rows from source answers (GitHub, awesome lists, npm, crates.io, ecosyste.ms) and
merging of duplicates (pure). No I/O: the network is in `sources/remote_search.py`, ranking in
`ranking.py`, scoring in `coverage.py`."""

import re
import unicodedata
from collections.abc import Callable, Iterable
from typing import Any, TypeGuard

Candidate = dict[str, Any]  # a candidate row; its fields depend on the sources (JSON-like)
RepoResolver = Callable[[object], str | None]  # address → GitHub `owner/name` (from the I/O layer)
LIST_MAX = 6
DESCRIPTION_MAX = 350  # GitHub's limit for a repository description; other sources get the same
# repository name: no `..`, owner does not start with `.`, name is not a lone `.` (stays in the API)
REPO_NAME = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")
GITHUB_LINK = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
LIST_ROW = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")
# Unicode categories control (Cc: C0, C1; ESC, CSI, OSC) and format (Cf: zero width, direction
# overrides and isolates, BOM, soft hyphen, Arabic letter mark) never reach output (`sanitize`):
# no invisible text, no direction tricks. ZWNJ and ZWJ stay only between `SIDE_CATEGORY` chars.
DELETED_CATEGORIES, JOINER = frozenset({"Cc", "Cf"}), frozenset({"\u200c", "\u200d"})
SIDE_CATEGORY = ("L", "M", "So", "Sk")  # letter, mark (incl. VS16), emoji and skin tone (prefixes)
# table columns; "?" when unknown
METRICS = ("stars", "last_push", "last_release", "license", "usage", "open_issues", "owner",
           "scorecard")  # fmt: skip


def is_repo(name: object) -> TypeGuard[str]:
    """Tell whether `name` is an `owner/name` safe to put in a GitHub API path (`REPO_NAME`)."""
    return isinstance(name, str) and bool(REPO_NAME.fullmatch(name))


def candidate_from_repo(r: dict[str, Any]) -> Candidate:
    """Build a candidate row from a GitHub repository object; missing fields stay "?". A
    malformed `full_name` (with `..`, say) raises `ValueError`: this is the only way a repository
    name reaches an API path."""
    if not is_repo(name := r.get("full_name")):
        raise ValueError("malformed repository name")
    owner = _typed(r.get("owner"), dict, {}).get("type")
    link, topics = r.get("html_url"), _typed(r.get("topics"), list, [])
    topics = [k for k in topics if isinstance(k, str)]
    description = _typed(r.get("description"), str, "")
    stars = r.get("stargazers_count")
    url = link if str(link).startswith("https://github.com/") else f"https://github.com/{name}"
    return {
        "name": name,
        "url": url,
        "stars": stars if isinstance(stars, int) and not isinstance(stars, bool) else "?",
        "last_push": (_typed(r.get("pushed_at"), str, "") or "?")[:10],
        "created": (_typed(r.get("created_at"), str, "") or "?")[:10],
        "homepage": _typed(r.get("homepage"), str, "") or "?",
        "license": _typed(_typed(r.get("license"), dict, {}).get("spdx_id"), str, "") or "none",
        "open_issues": _typed(r.get("open_issues_count"), int, "?"),
        "owner": {"Organization": "organization", "User": "person"}.get(str(owner), "?")
        + (" · archived" if r.get("archived") else ""),
        "scorecard": "?",
        "last_release": "?",
        "usage": "?",
        "sources": [],
        "language": _typed(r.get("language"), str, ""),
        "archived": bool(r.get("archived")),
        "text": " ".join([name, description, *topics]),
        "topics": topics,
        "description": description or "?",
    }


def _typed(value: object, kind: type, default: Any) -> Any:
    """Return a JSON field's value, or `default` if it has the wrong type."""
    return value if isinstance(value, kind) else default


def repo_list(found: object) -> tuple[list[tuple[int, Candidate]], int]:
    """Return the repository objects of a GitHub page as (original rank, candidate) and the
    number of malformed items; a broken item drops only itself. Raise `TypeError` for a
    non-list."""
    if not isinstance(found, list):
        raise TypeError("not a list of items")
    good, broken = [], 0
    for rank, r in enumerate(found, 1):
        try:
            good.append((rank, candidate_from_repo(r)))
        except (ValueError, AttributeError, TypeError):
            broken += 1
    return good, broken


def readme_intro(text: str, max_: int = 400) -> str:
    """Return the README's first plain text, without HTML, images, badges, code blocks and link
    targets. The input is untrusted: it is cut first and the patterns use bounded quantifiers, so
    an unclosed sequence cannot take quadratic time."""
    text = text[: max_ * 20]
    image = r"!\[[^\[\]\n]{0,300}\]\([^()\s]{0,500}\)"
    text = re.sub(rf"```[^`]{{0,2000}}```|<!--[^>]{{0,500}}-->|<[^<>]{{0,500}}>|{image}", " ", text)
    text = re.sub(r"\[([^\[\]\n]{0,300})\]\([^()\s]{0,500}\)", r"\1", text)
    return " ".join(re.sub(r"[#*_`>|!]", " ", text).split())[:max_]


def empty_candidate(name: str, link: str) -> Candidate:
    """Build an empty candidate row with unknown (`?`) metrics."""
    return {"name": name, "url": link, **dict.fromkeys(METRICS, "?"), "sources": []}


def candidate_from_link(title: str, link: str) -> Candidate:
    """Build a repository candidate if the link is a GitHub repository with a valid name, else an
    empty candidate named by the title."""
    m = GITHUB_LINK.fullmatch(link)
    if m and REPO_NAME.fullmatch(m.group(1)):
        return empty_candidate(m.group(1), f"https://github.com/{m.group(1)}")
    return empty_candidate(title, link)


def _side_ok(text: str, rank: int) -> bool:
    return 0 <= rank < len(text) and unicodedata.category(text[rank]).startswith(SIDE_CATEGORY)


def sanitize(text: object) -> str:
    """Clean outside text before output; the one shared filter for the table, JSON, exam report,
    errors and stderr. Line breaks and tabs become spaces; other characters in
    `DELETED_CATEGORIES` are dropped, so no terminal escape (such as an OSC 52 clipboard write)
    or invisible format character is printed. Only ZWNJ and ZWJ stay, and only between letters,
    marks or emoji in the original text (family emoji, Persian spelling); safety comes first."""
    plain = re.sub(r"[\t\n\r]", " ", str(text))
    if plain.isascii() and plain.isprintable():
        return plain
    return "".join(
        k
        for i, k in enumerate(plain)
        if unicodedata.category(k) not in DELETED_CATEGORIES
        or (k in JOINER and _side_ok(plain, i - 1) and _side_ok(plain, i + 1))
    )


def cell(text: object) -> str:
    """Return a Markdown table cell or row: `sanitize` with `|` escaped."""
    return sanitize(text).replace("|", "\\|")


def sanitize_data(data: Any) -> Any:  # JSON-like data (dict, list, number, text)
    """Clean JSON output: every nested string, keys included, goes through `sanitize`."""
    if isinstance(data, str):
        return sanitize(data)
    if isinstance(data, dict):
        return {sanitize(k): sanitize_data(v) for k, v in data.items()}
    if isinstance(data, list | tuple):
        return [sanitize_data(v) for v in data]
    return data


def small(text: str) -> str:
    """Lower-case for search: the Turkish capital dotted I (U+0130) becomes a plain i. Python's
    `lower` adds a combining dot (U+0307) that the word pattern splits off ('Izmir' would become
    'zmir'), so the dot is dropped. I is not mapped to the dotless i (English queries would
    break)."""
    return text.lower().replace("\u0307", "")


def words(query: str) -> list[str]:
    """Return the query's words of three or more letters, unique and in order, or the query
    itself if there are none."""
    phrases = [k for k in re.findall(r"\w+", small(query)) if len(k) >= 3]
    return list(dict.fromkeys(phrases)) or [small(query).strip()]


SUFFIX = re.compile(r"(?:ies|es|s|y|ing|ers|er)$")  # rough root: vulnerability ~ vulnerabilities
ROOT_MIN = 4  # a shorter root matches wrongly: string → str (streaming), water → wat (watch)


def root(phrase: str) -> str:
    """Return the word's rough root: merges → merg. A root has at least `ROOT_MIN` letters (five
    when y drops: proxy → prox would match proximity); ss, us and is are not plurals (class →
    clas would match clash)."""
    m = SUFFIX.search(phrase)
    if not m or phrase.endswith(("ss", "us", "is")):
        return phrase
    remaining = len(phrase) - len(m.group())
    return phrase[: m.start()] if remaining >= ROOT_MIN + (m.group() == "y") else phrase


def matched(phrases: Iterable[str], text: str) -> int:
    """Count the query words whose root starts a word in the text: hook in hooks, code in
    qr-code, vulnerability in vulnerabilities."""
    return sum(bool(re.search(rf"\b{re.escape(root(s))}", small(text))) for s in phrases)


def search_list(text: str, query: str) -> list[Candidate]:
    """Return the rows of an awesome README with a query word in the title, best match first."""
    phrases, found = words(query), []
    threshold = (len(phrases) + 1) // 2  # at least half the words in title or description
    for row in text.splitlines():
        m = LIST_ROW.match(row)
        if not m or m.group(1).startswith("!"):
            continue
        title, link = m.group(1), m.group(2)
        in_title, total = matched(phrases, title), matched(phrases, f"{title} {m.group(3)}")
        if in_title and total >= threshold:
            found.append((in_title * 2 + total, title, link, m.group(3)))
    found.sort(key=lambda b: -b[0])
    return [
        candidate_from_link(title, link)
        | {"description": description.strip(" -\u2013\u2014:") or "?"}
        for _, title, link, description in found[:LIST_MAX]
    ]


def package_candidate(
    name: str, description: str | None, repo: str | None, record_downloads: tuple[str, int | None]
) -> Candidate:
    """Build a candidate from a package record: named by `repo` (a resolved GitHub `owner/name`)
    if there is one, so it merges with other sources, else by package name and registry page.
    `record_downloads` is (registry page, monthly downloads)."""
    record, monthly_downloads = record_downloads
    valid = repo if repo and REPO_NAME.fullmatch(repo) else None
    row_name, link = (valid, f"https://github.com/{valid}") if valid else (name, record)
    return empty_candidate(row_name, link) | {
        "text": f"{name} {description or ''}",
        "monthly_downloads": monthly_downloads,
        "description": description or "?",
    }


def npm_candidate(o: dict[str, Any], repo_parse: RepoResolver) -> Candidate:
    """Build a candidate from an npm search object (monthly downloads in `downloads.monthly`).
    `repo_parse` resolves the repository address; the real host check is in the I/O layer
    (`github_urls.github_repo`)."""
    p = o["package"]
    record = f"https://www.npmjs.com/package/{p['name']}"
    repo = repo_parse((p.get("links") or {}).get("repository"))
    monthly = (o.get("downloads") or {}).get("monthly")
    candidate = package_candidate(p["name"], p.get("description"), repo, (record, monthly))
    return candidate | {"ecosystem": "npm"}


def crate_candidate(c: dict[str, Any], repo_parse: RepoResolver) -> Candidate:
    """Build a candidate from a crates.io search object (a third of the last 90 days' downloads)."""
    record = f"https://crates.io/crates/{c['name']}"
    monthly = (c.get("recent_downloads") or 0) // 3
    repo = repo_parse(c.get("repository"))
    candidate = package_candidate(c["name"], c.get("description"), repo, (record, monthly))
    return candidate | {"ecosystem": "cargo"}


def _top(packages: list[dict[str, Any]], field: str) -> int | None:
    """Return the largest count, or None if no package gives one (Go binaries report none)."""
    counts = [p[field] for p in packages if isinstance(p.get(field), int)]
    return max(counts) if counts else None


def _number_text(count: int | None) -> str:
    return "?" if count is None else f"{count:,}"


def package_summary(packages: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize ecosyste.ms package records (one repository, one ecosystem): last release date,
    most monthly downloads and dependent repositories ("?" if unknown), the most downloaded
    package with its version, and the record's license (`package_license`, for display only).
    Empty input gives an empty dict."""
    if not packages:
        return {}
    dates = [p["latest_release_published_at"] or "" for p in packages]
    download, dependents = _top(packages, "downloads"), _top(packages, "dependent_repos_count")
    licenses = packages[0].get("normalized_licenses") or []
    usage = f"{_number_text(download)}/month · {_number_text(dependents)} dependents"
    return {
        "last_release": max(dates)[:10] or "?",
        "monthly_downloads": download,
        "dependents": dependents,
        "usage": "?" if download is None and dependents is None else usage,
        "package": (packages[0].get("name"), packages[0].get("latest_release_number")),
    } | ({"package_license": " OR ".join(map(str, licenses))} if licenses else {})


def _merge(existing: Candidate, a: Candidate) -> None:
    """Add another source's text (for relevance: "tmux source code" + "Terminal multiplexer") and
    merge the package manager lists."""
    if a.get("text") and a["text"] not in (existing.get("text") or ""):
        existing["text"] = f"{existing.get('text') or ''} {a['text']}".strip()
    for package in a.get("packaged_in", []):
        if package not in existing.setdefault("packaged_in", []):
            existing["packaged_in"].append(package)


def fill(existing: Candidate, a: Candidate) -> None:
    """Replace "?" or None with known values from the same candidate's row in another source."""
    for field, value in a.items():
        if existing.get(field, "?") in ("?", None) and value not in ("?", None):
            existing[field] = value


def add_candidates(candidates: dict[str, Candidate], new: Iterable[Candidate], source: str) -> None:
    """Add candidates, one row per repository (case-insensitive): sources merge, known values
    replace "?", texts and package lists merge."""
    for a in new:
        existing = candidates.setdefault(a["name"].lower(), a)
        if existing is not a and "rrf" in a:
            existing["rrf"] = existing.get("rrf", 0.0) + a["rrf"]  # source ranks add up
        fill(existing, a)
        if existing is not a:
            _merge(existing, a)
        label = f"{source} ({a['hn']})" if "hn" in a else source
        if label not in existing["sources"]:
            existing["sources"].append(label)
