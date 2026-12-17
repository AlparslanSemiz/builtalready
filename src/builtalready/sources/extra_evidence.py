"""Extra evidence for a tool with a short README (for the judge; network and the local hub index).
Some well-known tools only link to their documentation site in the README (measured: 13 of 148
correct tools; DokuWiki, Zotero, Pagefind, mdBook) and fell back when the README could not prove
the conditions. If the README intro is shorter than `SHORT`, two sources are added
(`extra_evidence`; `judging.candidate_data`): the list descriptions of the hub index (local, no
request) and, in a deep search, the tool's own home page (the `homepage` on GitHub; https only,
one page, obeys robots.txt). An unreadable source stays empty and is not an error. The text is
untrusted data: it passes the same fence and quote rules as the README."""

import functools
import ipaddress
import urllib.parse
import urllib.robotparser
from html.parser import HTMLParser

from builtalready.core.parsing import Candidate, is_repo
from builtalready.infra import concurrency, errors, net
from builtalready.infra.net import NotApplicable, Unavailable
from builtalready.sources import hub_index, remote_search

SHORT = 1000  # characters: extra evidence is looked up if the README intro is shorter
PAGE_MAX, PAGE_COUNT = 3000, 8  # characters per page; home pages per run
SKIPPED = {"script", "style", "noscript", "svg", "nav", "footer", "template"}
INLINE_TAGS = {"a", "abbr", "b", "code", "em", "i", "kbd", "mark", "small", "span", "strong", "sub"}


class _PlainText(HTMLParser):
    """HTML to plain text: `SKIPPED` elements are dropped, a block element breaks the line (a
    clause border) and `meta description` comes first."""

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self.depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "meta" and attributes.get("name") == "description":
            self.chunks.append(f"{attributes.get('content') or ''}\n")
        self.depth += tag in SKIPPED
        self.chunks.append("" if tag in INLINE_TAGS else "\n")

    def handle_endtag(self, tag: str) -> None:
        self.depth = max(0, self.depth - (tag in SKIPPED))
        self.chunks.append("" if tag in INLINE_TAGS else "\n")

    def handle_data(self, data: str) -> None:
        if not self.depth:
            self.chunks.append(data)


def plain_text(html: str) -> str:
    """Plain text of the page: non-empty lines joined with ". ", at most `PAGE_MAX` characters."""
    extractor = _PlainText()
    extractor.feed(html)
    rows = (" ".join(s.split()) for s in "".join(extractor.chunks).split("\n"))
    return ". ".join(dict.fromkeys(s for s in rows if s))[:PAGE_MAX]


def address(raw: object) -> str | None:
    """The home page address to read (http becomes https), or None. Not read: IP addresses, names
    without a dot, addresses with a port or a user, and GitHub itself."""
    chunk = urllib.parse.urlsplit(str(raw or "").strip())
    host = chunk.hostname or ""
    if chunk.scheme not in ("http", "https") or chunk.netloc != host or "." not in host:
        return None
    if host.removeprefix("www.") == "github.com" or _is_ip(host):
        return None
    return urllib.parse.urlunsplit(("https", host, chunk.path or "/", chunk.query, ""))


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _allowed(target: str) -> bool:
    """Does robots.txt allow this page? Missing or 4xx: yes; unreadable: no."""
    rule = urllib.robotparser.RobotFileParser()
    try:
        rule.parse(
            remote_search.read_https(urllib.parse.urljoin(target, "/robots.txt")).splitlines()
        )
    except Unavailable as error:
        return 400 <= (error.http.state or 0) < 500
    return rule.can_fetch(net.USER_AGENT, target)


def homepage(candidate: Candidate) -> str:
    """Plain text of the tool's home page; empty without an address, permission or answer."""
    if (target := address(candidate.get("homepage"))) is None:
        return ""
    try:
        return plain_text(remote_search.read_https(target)) if _allowed(target) else ""
    except errors.ERRORS:
        return ""


def add(candidates: list[Candidate], page: bool) -> int:
    """Write `extra_evidence` (the list description, and the home page if `page`) to repos with a
    short README. Returns how many candidates have extra evidence."""
    short = [
        a for a in candidates if is_repo(a["name"]) and len(a.get("judge_readme") or "") < SHORT
    ]
    try:
        listed = (
            hub_index.descriptions([a["name"] for a in short])
            if short and hub_index.is_enabled()
            else {}
        )
    except NotApplicable:
        listed = {}
    read = [functools.partial(homepage, a) for a in short[:PAGE_COUNT]] if page else []
    pages = [g.result() for g in concurrency.run_concurrently(read)]
    pages += [""] * (len(short) - len(pages))
    for a, text in zip(short, pages, strict=True):
        a["extra_evidence"] = "\n".join(m for m in (listed.get(a["name"].lower()), text) if m)
    return sum(bool(a["extra_evidence"]) for a in short)
