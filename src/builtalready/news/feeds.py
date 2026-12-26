"""Feeds of the weekly scan for new tools (`news.scan` uses them).

They are the GitHub Trending RSS mirror, Show HN (Algolia), the Console.dev tools feed, the weekly
issue of selfh.st, This Week in Rust, and the last week of the fresh catalog (a local file). Only
official feeds or APIs (robots allow them), with a neutral client name (`infra.net.fetch`).

Feed text is untrusted data. There is no XML parser: a feed with a DTD or entity definition is
rejected and entities are not expanded; only the fixed HTML escapes are opened. Bounded regular
expressions read title, link, date and repository address, within the limits below.

A source that fails raises `Unavailable` (the caller writes the note)."""

import contextlib
import html
import re
import sqlite3
import urllib.parse
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import NamedTuple

from builtalready.core.candidate_rows import is_repo
from builtalready.core.texts.hub_text import safe_address
from builtalready.infra.net import NotApplicable, Unavailable, fetch, read_list
from builtalready.sources.local import catalog

MAX = 4 << 20  # bytes of a body
ITEM_MAX = 100  # items of a feed
CHUNK_MAX = 200_000  # characters of an item
REPO_MAX = 150  # repositories of a page
TREND = "https://mshibanami.github.io/GitHubTrendingRSS/{period}/{language}.xml"
TREND_LANGUAGES = ("all", "python", "typescript", "go", "rust")
HN = "https://hn.algolia.com/api/v1/search?"
HN_SCORE = 20  # points, at least
HN_MAX = 200  # posts
CONSOLE = "https://console.dev/tools/rss.xml"
SELFHST = "https://selfh.st/rss/"
SELFHST_ISSUE = re.compile(r"https://selfh\.st/weekly/[\d-]{10}/")  # address of a weekly issue
TWIR = "https://this-week-in-rust.org/atom.xml"
FRESH_MAX = 25  # repositories
FRESH_STALE = 14  # days: an older last snapshot is "stale"
REPO_ADDRESS = re.compile(  # root address: no pull request, commit or file path after it
    r"https?://github\.com/([A-Za-z\d-]{1,39})/([\w.-]{1,100})/?(?=[\"'<>\s)#?&]|$)"
)
FORGES = re.compile(
    r"https://(github\.com|gitlab\.com|codeberg\.org)/([\w.-]{1,100})/([\w.-]{1,100})"
)
RESERVED = frozenset(  # GitHub's own paths: not a repository owner
    {"about", "apps", "collections", "features", "marketplace", "orgs", "settings", "sponsors"}
    | {"topics", "trending", "users"}
)


class FeedResult(NamedTuple):
    """Result of one source in this run: the number of entries, GitHub repositories
    (`owner/name`), tools outside GitHub (`{name, url, description}`; the link only if
    `safe_address` accepts it) and a note."""

    given: int
    repos: list[str]
    outside: list[dict[str, str]]
    note: str = ""


def items(text: str) -> list[str]:
    """RSS `item` or Atom `entry` chunks (at most `ITEM_MAX`, each at most `CHUNK_MAX`)."""
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise Unavailable("the feed carries a DTD or entity definition: not read")
    if not re.search(r"<(?:rss|feed|rdf:RDF)[\s>]", text):
        raise Unavailable("the answer is no feed")
    chunks = re.split(r"<(?:item|entry)[\s>]", text)[1:]
    return [chunk[:CHUNK_MAX] for chunk in chunks[:ITEM_MAX]]


def field(chunk: str, name: str) -> str:
    """Text of the first `<name>` element of the chunk (CDATA stripped, HTML escapes opened);
    empty if there is none."""
    match = re.search(rf"<{name}\b[^>]{{0,200}}>(.{{0,{CHUNK_MAX}}}?)</{name}>", chunk, re.DOTALL)
    if not match:
        return ""
    return html.unescape(re.sub(r"^\s*<!\[CDATA\[(.*)\]\]>\s*$", r"\1", match.group(1), flags=re.S))


def item_link(chunk: str) -> str:
    """The link of an item: RSS `<link>text</link>` or Atom `<link href="...">`."""
    if link := field(chunk, "link").strip():
        return link
    match = re.search(r'<link\b[^>]{0,200}?href="([^"]{1,500})"', chunk)
    return html.unescape(match.group(1)) if match else ""


def iso_date(chunk: str) -> datetime | None:
    """`pubDate` (RFC 822) or `published`/`updated` (ISO); None if it cannot be read."""
    try:
        if value := field(chunk, "pubDate").strip():
            moment = parsedate_to_datetime(value)
        else:
            moment = datetime.fromisoformat(
                field(chunk, "published").strip() or field(chunk, "updated")
            )
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def repos_from_text(text: str) -> list[str]:
    """GitHub repository root addresses in the text (`owner/name`; not a pull request, commit
    or file address), unique in first-seen order, at most `REPO_MAX`."""
    found = []
    for match in REPO_ADDRESS.finditer(html.unescape(text)):
        name = f"{match.group(1)}/{match.group(2).rstrip('.').removesuffix('.git')}"
        if match.group(1).lower() not in RESERVED and is_repo(name):
            found.append(name)
    return list(dict.fromkeys(found))[:REPO_MAX]


def _is_recent(moment: datetime | None, now: datetime, days: int) -> bool:
    """Is the entry inside the window? Compared by day, so a weekly issue does not slip out
    because of its time of day."""
    return moment is not None and moment.date() >= (now - timedelta(days=days)).date()


def trending(days: int, _now: datetime) -> FeedResult:
    """Trending mirror (the period follows `days`); a language that fails goes to the note, and
    `Unavailable` is raised if all fail."""
    if days <= 1:
        period = "daily"
    elif days <= 7:
        period = "weekly"
    else:
        period = "monthly"
    given, repos, notes = 0, [], []
    for language in TREND_LANGUAGES:
        try:
            chunks = items(fetch(TREND.format(period=period, language=language), size_max=MAX))
        except Unavailable as error:
            notes.append(f"{language}: {error}"[:80])
            continue
        given += len(chunks)
        repos += [repo for chunk in chunks for repo in repos_from_text(item_link(chunk))[:1]]
    if len(notes) == len(TREND_LANGUAGES):
        raise Unavailable("; ".join(notes))
    return FeedResult(given, list(dict.fromkeys(repos)), [], "; ".join(notes))


def hn(days: int, now: datetime) -> FeedResult:
    """Show HN (Algolia): GitHub, GitLab or Codeberg repositories with `HN_SCORE`+ points in the
    last `days` days."""
    filter_expr = f"created_at_i>{int(now.timestamp()) - days * 86400},points>={HN_SCORE}"
    query = {"tags": "show_hn", "numericFilters": filter_expr, "hitsPerPage": HN_MAX}
    hits = read_list(fetch(HN + urllib.parse.urlencode(query)), "hits")[:HN_MAX]
    repos, outside = [], []
    for hit in (hit for hit in hits if isinstance(hit, dict)):
        match = FORGES.match(str(hit.get("url") or ""))
        if not match:
            continue
        forge, owner, repository = match.groups()
        name = f"{owner}/{repository.removesuffix('.git')}"
        if forge != "github.com":
            # the address is built only from the matched safe parts
            title = str(hit.get("title") or "").removeprefix("Show HN:").strip()
            root = f"https://{forge}/{name}"
            outside.append({"name": f"{forge}/{name}", "url": root, "description": title})
        elif is_repo(name):
            repos.append(name)
    return FeedResult(len(hits), list(dict.fromkeys(repos)), outside)


def console(days: int, now: datetime) -> FeedResult:
    """Console.dev tool selection (no sponsors): the link goes to the product site, the
    repository is not resolved."""
    outside = []
    for chunk in items(fetch(CONSOLE, size_max=MAX)):
        title = field(chunk, "title").strip()
        if (
            not _is_recent(iso_date(chunk), now, days)
            or "Sponsor" in f"{title} {field(chunk, 'category')}"
        ):
            continue
        first = re.search(r"<p>(.{0,400}?)</p>", field(chunk, "description"), re.DOTALL)
        description = re.sub(r"<[^<>]{0,200}>", "", first.group(1)) if first else ""
        link = item_link(chunk)
        url = link if safe_address(link) else ""
        outside.append({"name": title, "url": url, "description": description})
    return FeedResult(len(outside), [], outside)


def selfhst(days: int, now: datetime) -> FeedResult:
    """selfh.st: repositories on the pages of the weekly issues in the window (at most two
    issues)."""
    chunks = items(fetch(SELFHST, size_max=MAX))
    issues = [
        item_link(chunk).strip() for chunk in chunks if _is_recent(iso_date(chunk), now, days)
    ]
    issues = [link for link in issues if SELFHST_ISSUE.fullmatch(link)]
    repos = [repo for link in issues[:2] for repo in repos_from_text(fetch(link, size_max=MAX))]
    return FeedResult(len(issues), list(dict.fromkeys(repos)), [])


def twir(days: int, now: datetime) -> FeedResult:
    """This Week in Rust: repositories of the issues in the window. A link in more than half of
    the issues of the feed is a template (it does not change per issue) and does not count."""
    chunks = items(fetch(TWIR, size_max=MAX))
    per_issue = [
        set(repos_from_text(field(chunk, "content") or field(chunk, "summary"))) for chunk in chunks
    ]
    template = {
        repo
        for repo in set().union(*per_issue)
        if sum(repo in issue for issue in per_issue) * 2 > len(per_issue) > 2
    }
    selected = [
        issue
        for chunk, issue in zip(chunks, per_issue, strict=True)
        if _is_recent(iso_date(chunk), now, days)
    ]
    return FeedResult(len(selected), sorted(set().union(*selected) - template), [])


def fresh(days: int, now: datetime) -> FeedResult:
    """Fresh catalog (`builtalready build-fresh-catalog`): the `FRESH_MAX` most starred repositories
    that are not archived and were pushed in the `days` days before the last snapshot (outside
    the catalog: newborn or growing). Not applicable when the file is missing."""
    path = catalog.fresh_path()
    last = catalog.metadata(path).get("last_snapshot", "")[:10]
    if not path.is_file() or not last:
        raise NotApplicable("no fresh catalog (builtalready build-fresh-catalog)")
    limit = (date.fromisoformat(last) - timedelta(days=days)).isoformat()
    sql = "SELECT name FROM repo WHERE pushed_at >= ? AND NOT archived ORDER BY stars DESC LIMIT ?"
    with contextlib.closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        names = [str(row[0]) for row in database.execute(sql, (limit, FRESH_MAX))]
    stale = (now.date() - date.fromisoformat(last)).days > FRESH_STALE
    note = f"latest snapshot {last}" + (" (stale)" if stale else "")
    return FeedResult(len(names), [name for name in names if is_repo(name)], [], note)
