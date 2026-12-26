"""Network reads of the hub index (`hub_builder` calls them).

Each indexed hub of `hubs.toml` is split into parts (`Part`: an awesome list, an fmhy page, a
collection file). Each part is downloaded on its own and turned into rows (`hub_text`). Stack
Exchange has its own module (`stack_exchange`).

Only official APIs and raw repository files are read, with a neutral client name, and no raw
answer is written to disk:
- awesome.ecosyste.ms (anonymous 5,000 requests an hour; a `Budget` per run, `Stopped` on a 429);
- raw.githubusercontent.com, and the content and tree endpoints of GitHub (core quota; the search
  quota is not used);
- the data file of the CNCF landscape.

Each part carries the last push date of its repository (`Part.push`), so an incremental run fetches
only parts pushed after the download. For awesome lists the date comes free from the list index;
for the others it costs one core request per repository. CNCF data has none and is fetched again
once a week (`FRESH_DAYS`)."""

import csv
import dataclasses
import functools
import io
import re
import time
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from builtalready.core.candidate_rows import REPO_NAME
from builtalready.core.texts import hub_text
from builtalready.infra.net import Unavailable, fetch, github, read_json

ECO = "https://awesome.ecosyste.ms/api/v1"
RAW = "https://raw.githubusercontent.com"
CNCF = "https://landscape.cncf.io/data/full.json"
# a browser user agent gets 402
HEADERS = {"User-Agent": "need-index/1", "Accept": "application/json"}
PAGE_MAX = 64 << 20  # bytes; a page of the list index can be over 10 MB
FILE_MAX = 16 << 20  # bytes of a repository file
WAIT = 0.4  # seconds after each request to awesome.ecosyste.ms
RAW_WAIT = 0.15  # seconds after each README or file
CSV_MAX = 20_000  # rows of a CSV collection
# form of a hub record -> the fields it needs besides the common ones (explained in `hubs.toml`)
FORM_FIELDS: dict[str, tuple[str, ...]] = {
    "awesome": (),
    "awesome-family": ("pattern",),
    "awesome-selection": ("by_stars", "by_size"),
    "cncf": (),
    "collection": ("repo", "pattern"),
    "csv": ("repo", "file"),
    "markdown": ("repo", "files"),
    "stack-exchange": (),
    "topic": ("repo", "pattern"),
}
FRESH_DAYS = 7  # a part without a push date (CNCF) older than this many days is fetched again
sleep = time.sleep  # tests replace it with a fake


class Stopped(Exception):
    """awesome.ecosyste.ms returned 429 or the request budget of the run is used up.

    Progress is kept."""


class Part(NamedTuple):
    """A unit that is downloaded on its own.

    It has the progress key, the hub name and address in the index, the reader, and the last push
    date of its repository (ISO; empty if unknown)."""

    key: str
    hub: str
    address: str
    read: Callable[[], list[hub_text.Row]]
    push: str = ""


@dataclasses.dataclass
class Budget:
    """Request counter of one run for awesome.ecosyste.ms; it waits `WAIT` after each request."""

    limit: int
    counter: int = 0
    stopped: str = ""  # once stopped, no other request goes out in this run

    def json(self, url: str, kind: type = list) -> Any:
        """Return the JSON answer (untrusted: the caller checks its shape).

        Raise `Stopped` if the budget is used up or on a 429, and on later calls too."""
        if self.counter >= self.limit and not self.stopped:
            self.stopped = f"request budget used up ({self.limit})"
        if self.stopped:
            raise Stopped(self.stopped)
        self.counter += 1
        try:
            return read_json(fetch(url, HEADERS, PAGE_MAX), kind)
        except Unavailable as error:
            if error.http.state == 429:
                self.stopped = f"429 (request {self.counter})"
                raise Stopped(self.stopped) from error
            raise
        finally:
            sleep(WAIT)


def ecosystems_selection(budget: Budget, first: int, large: int) -> dict[str, str]:
    """Return the top `first` awesome lists by stars and the top `large` by number of items.

    The result maps the repository path to the last push date."""
    selected: dict[str, str] = {}
    for sort_key, top in (("stars", first), ("projects_count", large)):
        for page in range(1, -(-top // 100) + 1):
            query = {"per_page": 100, "sort": sort_key, "order": "desc", "page": page}
            selected |= list_paths(budget.json(f"{ECO}/lists?{urllib.parse.urlencode(query)}"))
    return selected


def list_paths(answer: list) -> dict[str, str]:
    """Return the valid repository paths of a list index answer, mapped to the last push date.

    The date is empty if missing. A malformed entry is dropped."""
    paths = {}
    for entry in answer:
        if not isinstance(entry, dict):
            continue
        url, repo = entry.get("url"), entry.get("repository")
        path = urllib.parse.urlsplit(url).path.strip("/") if isinstance(url, str) else ""
        pushed_at = repo.get("pushed_at") if isinstance(repo, dict) else None
        if REPO_NAME.fullmatch(path):
            paths[path] = pushed_at if isinstance(pushed_at, str) else ""
    return paths


def push(repo: str) -> str:
    """Return the last push date of a repository (one core request).

    If it cannot be read, return "" and the part stays as it is."""
    try:
        return str(read_json(github(f"repos/{repo}")).get("pushed_at") or "")
    except Unavailable:
        return ""


def list_(repo: str) -> list[hub_text.Row]:
    """Return the rows of the README of an awesome list (GitHub content endpoint, core quota)."""
    try:
        return list(
            hub_text.markdown(
                github(f"repos/{repo}/readme", raw=True), f"https://github.com/{repo}"
            )
        )
    finally:
        sleep(RAW_WAIT)


def raw(repo: str, path: str) -> str:
    """Return the raw text of a file in the repository (default branch)."""
    try:
        return fetch(f"{RAW}/{repo}/HEAD/{urllib.parse.quote(path)}", None, FILE_MAX)
    finally:
        sleep(RAW_WAIT)


def tree(repo: str, pattern: str) -> list[str]:
    """Return the file paths in the repository tree that match `pattern` (one core request). A cut
    answer is an error: the files it lacks would count as deleted."""
    data = read_json(github(f"repos/{repo}/git/trees/HEAD", {"recursive": 1}))
    if data.get("truncated"):
        raise Unavailable(f"{repo}: GitHub cut the list of files")
    nodes = data.get("tree") if isinstance(data.get("tree"), list) else []
    paths = (node.get("path") for node in nodes if isinstance(node, dict))
    return [path for path in paths if isinstance(path, str) and re.fullmatch(pattern, path)]


def family(repo: str, pattern: str) -> list[str]:
    """Return the `owner/<pattern>…` repositories that the root README of a family links."""
    found = re.findall(
        rf"github\.com/([\w.-]+/{re.escape(pattern)}[\w.-]*)", raw(repo, "README.md")
    )
    return list(dict.fromkeys(name for name in found if REPO_NAME.fullmatch(name)))


def cncf() -> list[hub_text.Row]:
    """Return the items of the CNCF landscape."""
    data = read_json(fetch(CNCF, HEADERS, FILE_MAX))
    items = data.get("items") if isinstance(data.get("items"), list) else []
    return [row for item in items if (row := hub_text.cncf(item))]


def csv_file(repo: str, path: str, root: str) -> list[hub_text.Row]:
    """Return the rows of a CSV collection (with a header line), at most `CSV_MAX` rows."""
    reader = csv.DictReader(io.StringIO(raw(repo, path)))
    rows = (hub_text.csv_row(row, root) for _, row in zip(range(CSV_MAX), reader, strict=False))
    return [row for row in rows if row]


def md_page(repo: str, page: str, root: str, excluded: str) -> list[hub_text.Row]:
    """Return the rows of the Markdown collection `docs/<page>.md`, without sections that match
    `excluded`."""
    pattern = re.compile(excluded) if excluded else None
    return list(hub_text.markdown(raw(repo, f"docs/{page}.md"), f"{root}{page}", pattern))


def tree_file(repo: str, path: str, name: str, page: str) -> list[hub_text.Row]:
    """Return the rows of one file from the tree.

    It is a topic if `page` is empty, else a collection (`page` is the pattern of the section
    address)."""
    text = raw(repo, path)
    return (
        hub_text.collection(text, page.format(name), name) if page else [hub_text.topic(text, name)]
    )


def _days_ago(days: int) -> str:
    """Return the date `days` days ago (ISO), as the push date of a part that has none."""
    return (datetime.now(UTC).date() - timedelta(days=days)).isoformat()


def _list_part(path: str, pushed_at: str) -> Part:
    address = f"https://github.com/{path}"
    return Part(f"list:{path}", path, address, functools.partial(list_, path), pushed_at)


def _file_parts(hub: dict[str, Any]) -> list[Part]:
    """Return the parts of hubs that are read from repository files.

    These are Markdown pages, a CSV file, or collection or topic files in the tree. All parts
    share the push date of the repository."""
    name, repo, address, last = hub["name"], hub["repo"], hub["url"], push(hub["repo"])
    if hub["form"] == "markdown":
        excluded = hub.get("excluded", "")
        return [
            Part(
                f"{name}:{page}",
                name,
                address,
                functools.partial(md_page, repo, page, address, excluded),
                last,
            )
            for page in hub["files"]
        ]
    if hub["form"] == "csv":
        read = functools.partial(csv_file, repo, hub["file"], address)
        return [Part(name, name, address, read, last)]
    return _tree_parts(hub, last)


def _tree_parts(hub: dict[str, Any], last: str) -> list[Part]:
    """Return one part per tree file that matches the hub's `pattern`.

    The first group of `pattern` is the name of the file; `page` is the pattern of the section
    address (collections only)."""
    name, repo, address = hub["name"], hub["repo"], hub["url"]
    page = hub.get("page", address) if hub["form"] == "collection" else ""
    pattern = re.compile(hub["pattern"])
    parts = []
    for path in tree(repo, hub["pattern"]):
        if found := pattern.fullmatch(path):
            read = functools.partial(tree_file, repo, found.group(0), found.group(1), page)
            parts.append(Part(f"{name}:{found.group(1)}", name, address, read, last))
    return parts


def check_record(hub: dict[str, Any]) -> None:
    """Raise `ValueError` that names the hub if its form is unknown or a field of the form is
    missing."""
    form = hub["form"]
    if form not in FORM_FIELDS:
        raise ValueError(f"hubs.toml: {hub['name']}: unknown form {form!r}: {sorted(FORM_FIELDS)}")
    if missing := [field for field in FORM_FIELDS[form] if field not in hub]:
        raise ValueError(f"hubs.toml: {hub['name']}: form {form!r} needs {missing}")


def chunks(hub: dict[str, Any], budget: Budget) -> list[Part]:
    """Return the parts of a hub record to download; a listing request, if needed, goes out here."""
    check_record(hub)
    form = hub["form"]
    if form == "awesome-selection":
        selected = ecosystems_selection(budget, hub["by_stars"], hub["by_size"])
        return [_list_part(path, pushed_at) for path, pushed_at in selected.items()]
    if form in ("awesome", "awesome-family"):
        paths = family(hub["name"], hub["pattern"]) if form == "awesome-family" else [hub["name"]]
        return [_list_part(path, push(path)) for path in paths]
    if form == "cncf":
        # the data is rebuilt every day and has no push date: fetch again every `FRESH_DAYS`
        return [Part(hub["name"], hub["name"], hub["url"], cncf, _days_ago(FRESH_DAYS))]
    return _file_parts(hub)
