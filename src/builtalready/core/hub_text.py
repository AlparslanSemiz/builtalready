"""Pure readers for the hub index: turn downloaded hub text into common rows (`Row`: section
path, section address, name, address, description).

Formats: awesome.ecosyste.ms list items, Markdown lists (README, fmhy), CNCF landscape
`full.json` items, plain YAML (GitHub Explore collections and topics, OSS Insight collections;
only `key: value` and `- item` lines, no YAML loader needed), CSV rows and Stack Exchange
questions. Input is untrusted: parsed only as text, with size and line limits, http(s) addresses
only; nothing is run or taken as an instruction. No I/O."""

import html
import re
import urllib.parse
from collections.abc import Iterator
from typing import Any, NamedTuple

from builtalready.core.parsing import REPO_NAME
from builtalready.core.recipe_text import github_name

TEXT_MAX, ROW_MAX, BYTES_MAX = 400, 50_000, 4 << 20  # one field; one document (lines, bytes)
ROW_LENGTH = 4096  # characters per line: patterns are linear, this also caps work per line
SECTION_SEPARATOR = " \u203a "  # a right angle quote between section path parts
# Patterns are linear (no ReDoS): no repeat can cross its neighbor's limit, or it is bounded and
# possessive.
TITLE = re.compile(r"^(#{1,6})\s+(.*)$")  # trailing spaces and # are dropped in code (`_title`)
ITEM = re.compile(r"^\s*(?:(?:[-*+]|\d+\.|\|)\s|<(?:details|li|tr|td)\b)")  # HTML: best-of
LINK = re.compile(
    r"!?\[([^\[\]]{0,300})\]\(\s{0,20}<?(https?://[^()\[\]\s<>]{1,500}+)>?[^()\n]{0,300}+\)"
)
MARK = re.compile(r"<[^<>]*>|[*_`|]+|\s/\s*$")
LABEL = re.compile(r"<[^<>]+>")
HTML_LINK = re.compile(  # link text cannot run into another link; at most 300 characters
    r'<a\s[^<>]{0,300}?href="(https?://[^"<>\s]{1,500})"[^<>]{0,300}>'
    r"((?:[^<]|<(?!/?a\b)){0,300}+)</a>",
    re.I,
)
PRECEDING = re.compile(r"^[^\w(]+")  # decoration before a title (►, ▷, emoji)
PARENT_FIELD = re.compile(r"\.(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")  # letters: no IP hosts
YAML_KEY = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")
YAML_ITEM = re.compile(r"^\s*-\s+(.+)$")
GENERAL = frozenset({  # link texts that are not tool names (the most common ones in the index)
    "paper", "pub", "github", "gitlab", "pypi", "conda", "npm", "view", "here", "repo", "website",
    "pdf", "twitter", "arxiv", "url", "source", "source code", "code", "demo", "docs",
    "documentation", "homepage", "home", "download", "app store", "play store", "blog", "video",
    "slides", "project", "official", "官网", "地址", "web", "site", "more", "details",
})  # fmt: skip
# A personal star dump ("Awesome Stars" output of tools like `starred`) is not an independent list
STAR_NAME = re.compile(r"(?:^|[-_.])(?:stars?|starred)(?:$|[-_.])", re.I)
STARS_TITLE = re.compile(r"^\W*(?:awesome\s+|my\s+)?(?:github\s+)?stars\b|\bstarred\b", re.I)
NOISE = ("shields.io", "badge", "stackexchange.com", "stackoverflow.com", "sstatic.net",
           "imgur.com", "wikipedia.org", "web.archive.org")  # fmt: skip


class Row(NamedTuple):
    """A common hub index row: the section (path and address), the tool (name, address) and its
    description."""

    section: str
    section_address: str
    name: str
    address: str
    description: str


def plain(text: object, max_: int = TEXT_MAX) -> str:
    """Return the plain text of Markdown or HTML: links become their text, tags and marks drop."""
    if not isinstance(text, str):
        return ""
    content = MARK.sub(" ", LINK.sub(r"\1", html.unescape(LABEL.sub(" ", text))))
    return " ".join(content.split()).strip(" -\u2013\u2014:")[:max_]


def anchor(title: str) -> str:
    """Return GitHub's heading anchor (lower case, letters, digits and dashes; space → dash)."""
    return re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-")


def is_http(address: object) -> bool:
    """Tell whether an address is http(s) with a host and not a badge, Stack Exchange internal or
    image host."""
    if not isinstance(address, str) or len(address) > 500:
        return False
    try:
        chunk = urllib.parse.urlsplit(address)
    except ValueError:
        return False
    host = (chunk.hostname or "").lower()
    return chunk.scheme in {"http", "https"} and bool(host) and not any(g in host for g in NOISE)


def safe_address(address: object) -> bool:
    """Tell whether an unverified (non-GitHub) address may appear as a link: `https`, no user
    info or port, a host with a letter top-level domain (no IP or numeric hosts), not localhost,
    and no backslash, space, quote, bracket (they break Markdown links) or control character."""
    if not isinstance(address, str) or len(address) > 500 or not address.isprintable():
        return False
    if any(k in address for k in '\\ <>"`()[]'):
        return False
    try:
        chunk = urllib.parse.urlsplit(address)
    except ValueError:
        return False
    host = chunk.hostname or ""  # netloc equal to host: no user info, no port
    return (chunk.scheme == "https" and chunk.netloc.lower() == host
            and bool(PARENT_FIELD.search(host)) and not host.endswith(".localhost"))  # fmt: skip


def visible_name(address: str) -> str:
    """Return a non-GitHub tool's display name: host (without www.) and path, at most 80
    characters. A path ends in "/" so it does not look like a GitHub `owner/name`."""
    chunk = urllib.parse.urlsplit(address.strip())
    path = chunk.path.strip("/")
    return f"{(chunk.hostname or '').removeprefix('www.')}{f'/{path}/' if path else ''}"[:80]


def key(address: str) -> str:
    """Return a tool's identity, lower case: `owner/name` for a GitHub repository, else host
    (without www.), path and query (`?id=` is a different page)."""
    if repo := github_name(address):
        return repo
    chunk = urllib.parse.urlsplit(address.strip())
    host = (chunk.hostname or "").lower().removeprefix("www.")
    query = f"?{chunk.query}" if chunk.query else ""
    return f"{host}{chunk.path.rstrip('/')}{query}".lower()


def markdown(text: str, root: str, excluded: re.Pattern[str] | None = None) -> Iterator[Row]:
    """Yield linked list items and table rows of a Markdown list; the section path comes from the
    headings. Code blocks are skipped, and rows whose section matches `excluded` are left out
    (fmhy's download sections, say). The address is the line's first http(s) link, or a GitHub
    repository on the same line if there is one."""
    path: list[str] = []
    code = False
    for row in _rows(text):
        if row.lstrip().startswith("```"):
            code = not code
        elif code:
            continue
        elif m := TITLE.match(row):
            level = len(m.group(1))
            path = [
                *path[: level - 1],
                *[""] * (level - 1 - len(path)),
                PRECEDING.sub("", plain(_title(m.group(2)), 80)),
            ]
        elif ITEM.match(row) and (link := _first_link(row)):
            section = SECTION_SEPARATOR.join(b for b in path if b)
            if excluded is None or not excluded.search(section):
                address = f"https://github.com/{d}" if (d := github_name(row)) else link[1]
                last = next((b for b in reversed(path) if b), "")
                remaining = row[row.find(link[1]) + len(link[1]) :].lstrip(')*>"')
                section_address = f"{root}#{anchor(last)}" if last else root
                yield Row(section, section_address, plain(link[0], 120), address, plain(remaining))


def _rows(text: str) -> list[str]:
    """Return the document's first `ROW_MAX` lines (from its first `BYTES_MAX` characters), each
    cut at `ROW_LENGTH`."""
    return [s[:ROW_LENGTH] for s in text[:BYTES_MAX].splitlines()[:ROW_MAX]]


def _title(text: str) -> str:
    """Strip trailing spaces and closing `#` marks from a heading (no regex: linear)."""
    i = len(text)
    while i and (text[i - 1].isspace() or text[i - 1] == "#"):
        i -= 1
    return text[:i]


def _first_link(row: str) -> tuple[str, str] | None:
    """Return the line's first named http(s) link as (text, address). Badges, images and generic
    texts ("paper", "GitHub", "PyPI") do not count: a line without a tool name is skipped."""
    links = [(m.start(), m.group(1), m.group(2)) for m in LINK.finditer(row)
              if not m.group(0).startswith("!")]  # fmt: skip
    links += [(m.start(), plain(m.group(2), 120), m.group(1)) for m in HTML_LINK.finditer(row)]
    for _, raw_text, address in sorted(links):
        content = raw_text.strip().lstrip("[").strip()
        if is_http(address) and content and not is_general(content):
            return content, address
    return None


def is_star_dump(hub: str, roots: dict[str, int]) -> bool:
    """Tell whether a hub is a personal star dump, which is not an independent list. A general
    rule, no name list: the repository name says stars/starred, or most tool rows sit under a root
    heading like "Awesome Stars" or "… Starred …" (`roots`: root heading → row count)."""
    starred = sum(n for root, n in roots.items() if STARS_TITLE.search(root))
    return bool(STAR_NAME.search(hub.rsplit("/", 1)[-1])) or 2 * starred > sum(roots.values())


def is_general(content: str) -> bool:
    """Tell whether link text is a generic label, not a tool name (`GENERAL`; decoration
    dropped)."""
    return PRECEDING.sub("", content.lower()).strip(" .:") in GENERAL


def cncf(item: Any) -> Row | None:  # an untrusted JSON object
    """Read a CNCF landscape item: primary repository or homepage; the section is category and
    subcategory."""
    if not isinstance(item, dict):
        return None
    repos = item.get("repositories")
    repos = repos if isinstance(repos, list) else []
    primary = [d.get("url") for d in repos if isinstance(d, dict)]
    address = next((a for a in [*primary, item.get("homepage_url")] if is_http(a)), None)
    if not address:
        return None
    section = SECTION_SEPARATOR.join(plain(item.get(a), 80) for a in ("category", "subcategory"))
    name = plain(item.get("name"), 120) or address
    return Row(section, "https://landscape.cncf.io/", name, address, plain(item.get("description")))


def plain_yaml(text: str) -> tuple[dict[str, str | list[str]], str]:
    """Read plain YAML or Markdown with front matter: (`key: value` and `- item` lists, body).
    Nesting, anchors and tags are not read: text only."""
    rows = _rows(text)
    preamble = rows[:1] == ["---"]
    last = rows.index("---", 1) if preamble and "---" in rows[1:] else len(rows)
    fields: dict[str, str | list[str]] = {}
    is_open = ""
    for row in rows[int(preamble) : last]:
        if m := YAML_KEY.match(row):
            is_open, value = m.group(1), m.group(2).strip().strip("'\"")
            fields[is_open] = value if value else []
        elif (m := YAML_ITEM.match(row)) and isinstance(fields.get(is_open), list):
            list_ = fields[is_open]
            if isinstance(list_, list):
                list_.append(m.group(1).strip().strip("'\""))
    return fields, "\n".join(rows[last + 1 :]) if preamble else ""


def collection(text: str, address: str, name: str) -> list[Row]:
    """Read a GitHub Explore or OSS Insight collection: one row per item (repository or
    address); the section is the collection's name, the description its text."""
    fields, body = plain_yaml(text)
    title = fields.get("display_name") or fields.get("name") or name
    items = fields.get("items")
    description = plain(body)
    rows = []
    for item in items if isinstance(items, list) else []:
        target = f"https://github.com/{item}" if REPO_NAME.fullmatch(item) else item
        if is_http(target):
            rows.append(Row(plain(str(title), 80), address, item[:120], target, description))
    return rows


def topic(text: str, name: str) -> Row:
    """Read a GitHub Explore topic: the topic page is a source to mine, not a tool."""
    fields, body = plain_yaml(text)
    title = plain(str(fields.get("display_name") or name), 80)
    short = fields.get("short_description")
    address = f"https://github.com/topics/{name}"
    return Row(title, address, title, address, plain(f"{short or ''} {body}"))


def csv_row(fields: dict[str, str], root: str) -> Row | None:
    """Read a toolleeo/cli-apps CSV row (category, name, homepage, git, description)."""
    address = next((a for a in (fields.get("git"), fields.get("homepage")) if is_http(a)), None)
    if not address:
        return None
    section = plain(fields.get("category"), 80)
    name = plain(fields.get("name"), 120) or address
    return Row(
        section, f"{root}#{anchor(section)}", name, address, plain(fields.get("description"))
    )


def question(data: Any, votes_min: int = 1) -> list[Row]:  # an untrusted JSON object
    """Read a Stack Exchange question: the plain title and body are need text; links in answers
    scoring at least `votes_min` are tools. The first row is the question itself (a source to
    mine, named by its title). User names and personal fields are not read."""
    link = data.get("url") if isinstance(data, dict) else None
    if not isinstance(data, dict) or not str(link).startswith("https://") or len(str(link)) > 500:
        return []
    title, body = plain(data.get("title"), 200), plain(data.get("body"), 600)
    rows = [Row(title, str(link), title, str(link), body)]
    answers = data.get("answers")
    for item in answers if isinstance(answers, list) else []:
        answer = item if isinstance(item, dict) else {}
        score, text = answer.get("score"), answer.get("body")
        if not isinstance(score, int) or score < votes_min or not isinstance(text, str):
            continue
        for raw_address, content in HTML_LINK.findall(text[:BYTES_MAX]):
            if is_http(address := html.unescape(raw_address)):
                name = plain(content, 120) or address
                rows.append(Row(title, str(link), name, address, f"{title} {body}"))
    return rows
