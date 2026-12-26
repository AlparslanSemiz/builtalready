"""Extra evidence for the judge about a tool whose README says little (network and local hub index).

- Short README: some well-known tools only link to their documentation site (measured: 13 of 148
  correct tools; DokuWiki, Zotero, Pagefind, mdBook) and fell back when the README could not prove
  the conditions. If the README intro is shorter than `SHORT`, `extra_evidence` adds the list
  descriptions of the hub index (no request) and, in a deep search, the tool's home page (the
  `homepage` on GitHub; https only, one page, obeys robots.txt).
- Long README that says little about features (measured: paperless-ngx): the second look also reads
  the first page of the documentation in the repository (`documentation`).

An unreadable source stays empty and is not an error. The text is untrusted data: it passes the same
fence and quote rules as the README (`judging.candidate_data`)."""

import functools
import ipaddress
import re
import urllib.parse
import urllib.robotparser
from html.parser import HTMLParser

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo
from builtalready.infra import concurrency, errors, net
from builtalready.infra.net import NotApplicable, Unavailable
from builtalready.sources import remote_search
from builtalready.sources.github import github_files
from builtalready.sources.local import hub_index

SHORT = 1000  # characters: extra evidence is looked up if the README intro is shorter
PAGE_MAX = 3000  # characters per page
PAGE_COUNT = 8  # home pages per run
DOCS_PAGE_MAX = 30_000  # characters of a page whose paragraphs are chosen by the conditions
DOCS_LINK = re.compile(r"\[([^\[\]]{0,300})\]\((https?://[^)\s]{1,500})\)")
DOCS_TEXT = re.compile(r"(?i)\b(?:docs?|documentation|manual|user guide|handbook)\b")
DOCS = (  # first pages of the documentation in a repository (MkDocs, Sphinx, Docusaurus, …)
    "docs/index.md", "docs/README.md", "docs/readme.md", "docs/introduction.md", "docs/intro.md",
    "docs/overview.md", "docs/features.md", "docs/index.rst", "docs/source/index.rst",
    "docs/docs/index.md", "docs/docs/intro.md", "doc/index.md", "doc/README.md", "FEATURES.md",
)  # fmt: skip
SKIPPED = {"script", "style", "noscript", "svg", "nav", "footer", "template"}
INLINE_TAGS = {"a", "abbr", "b", "code", "em", "i", "kbd", "mark", "small", "span", "strong", "sub"}


class _PlainText(HTMLParser):
    """HTML to plain text: `SKIPPED` elements are dropped, a block element breaks the line (a
    clause border) and `meta description` comes first."""

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self.depth = 0  # open `SKIPPED` elements

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "meta" and attributes.get("name") == "description":
            self.chunks.append(f"{attributes.get('content') or ''}\n")
        if tag in SKIPPED:
            self.depth += 1
        self.chunks.append("" if tag in INLINE_TAGS else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED:
            self.depth = max(0, self.depth - 1)
        self.chunks.append("" if tag in INLINE_TAGS else "\n")

    def handle_data(self, data: str) -> None:
        if not self.depth:
            self.chunks.append(data)


def plain_text(html: str, most: int = PAGE_MAX) -> str:
    """Plain text of the page: non-empty lines joined with ". ", at most `most` characters."""
    extractor = _PlainText()
    extractor.feed(html)
    rows = (" ".join(line.split()) for line in "".join(extractor.chunks).split("\n"))
    return ". ".join(dict.fromkeys(line for line in rows if line))[:most]


def address(raw: object) -> str | None:
    """The home page address to read (http becomes https), or None. Not read: IP addresses, names
    without a dot, addresses with a port or a user, and GitHub itself."""
    try:
        parts = urllib.parse.urlsplit(str(raw or "").strip())
    except ValueError:  # a template's `https://[your-domain]/`
        return None
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or parts.netloc != host or "." not in host:
        return None
    if host.removeprefix("www.") == "github.com" or _is_ip(host):
        return None
    return urllib.parse.urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _allowed(target: str) -> bool:
    """Does robots.txt allow this page? Missing or 4xx: yes (RFC 9309); unreadable or "too many
    requests": no."""
    robots = urllib.robotparser.RobotFileParser()
    try:
        robots.parse(
            remote_search.read_page(urllib.parse.urljoin(target, "/robots.txt")).splitlines()
        )
    except Unavailable as error:
        state = error.http.state or 0
        return 400 <= state < 500 and state != 429
    return robots.can_fetch(net.USER_AGENT, target)


def homepage(raw: object, most: int = PAGE_MAX) -> str:
    """Plain text of the tool's home page; empty without an address, permission or answer."""
    if (target := address(raw)) is None:
        return ""
    try:
        return plain_text(remote_search.read_page(target), most) if _allowed(target) else ""
    except errors.ERRORS:
        return ""


def docs_link(readme: str) -> str | None:
    """The first link of the README to its documentation site: `docs.` in the host name, or a link
    text that says so. A page on GitHub does not count."""
    for text, target in DOCS_LINK.findall(readme):
        if address(target) is None:
            continue
        host = urllib.parse.urlsplit(target).hostname or ""
        named = host.startswith(("docs.", "doc.")) or host.endswith(".readthedocs.io")
        if named or DOCS_TEXT.search(text):
            return target
    return None


def documentation(candidates: list[Candidate], readmes: dict[str, str]) -> dict[str, str]:
    """Repo name → text of its documentation: the first pages in the repository (one GraphQL
    request), else the documentation site that its README links to and the home page. A repo
    without any is absent."""
    files = github_files.read_files([candidate["name"] for candidate in candidates], DOCS)
    texts = {name: "\n\n".join(pages.values()) for name, pages in files.items() if pages}
    others = [candidate for candidate in candidates if candidate["name"] not in texts]
    wanted = []  # (repo, address of a page)
    for candidate in others[:PAGE_COUNT]:
        linked = docs_link(readmes.get(candidate["name"], ""))
        for page in dict.fromkeys((linked, candidate.get("homepage"))):
            if page:
                wanted.append((candidate["name"], page))
    reads = [functools.partial(homepage, page, DOCS_PAGE_MAX) for _, page in wanted]
    for (name, _), page in zip(wanted, concurrency.run_concurrently(reads), strict=True):
        if text := page.result():
            texts[name] = f"{texts[name]}\n\n{text}" if name in texts else text
    return texts


def add(candidates: list[Candidate], page: bool) -> int:
    """Write `extra_evidence` (the list description, and the home page if `page`) to repos with a
    short README. Returns how many candidates have extra evidence."""
    short = [
        candidate
        for candidate in candidates
        if is_repo(candidate["name"]) and len(candidate.get("judge_readme") or "") < SHORT
    ]
    listed = _list_descriptions(short)
    pages = _homepages(short[:PAGE_COUNT]) if page else []
    pages += [""] * (len(short) - len(pages))
    for candidate, text in zip(short, pages, strict=True):
        parts = (listed.get(candidate["name"].lower()), text)
        candidate["extra_evidence"] = "\n".join(part for part in parts if part)
    return sum(bool(candidate.get("extra_evidence")) for candidate in short)


def _list_descriptions(candidates: list[Candidate]) -> dict[str, str]:
    """What the lists of the hub index say; empty without candidates or a usable index."""
    if not candidates or not hub_index.is_enabled():
        return {}
    try:
        return hub_index.descriptions([candidate["name"] for candidate in candidates])
    except NotApplicable:
        return {}


def _homepages(candidates: list[Candidate]) -> list[str]:
    """The text of each tool's home page, read at the same time."""
    reads = [functools.partial(homepage, tool.get("homepage")) for tool in candidates]
    return [future.result() for future in concurrency.run_concurrently(reads)]
