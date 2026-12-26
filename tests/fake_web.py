"""A small fake of the public services that a search reads, at the lowest seam: the HTTPS opener of
`infra.net`. Every module that reads GitHub or a registry goes through it, so no test has to know
which module imports what. `conftest.web` installs it in process; `cli/test_child_process.py` puts
it into a real child process."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from email.message import Message

NEED = "split pdf pages"
# GitHub, Hacker News, npm and crates.io that find nothing: each reads its own list. An answer
# without the list is a failure (`net.read_list`)
NOTHING: dict[str, list] = {"items": [], "hits": [], "objects": [], "crates": []}


def repo(name: str, description: str, stars: int) -> dict:
    """A repository object as the GitHub REST API answers it."""
    return {
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": description,
        "stargazers_count": stars,
        "pushed_at": "2026-12-01T00:00:00Z",
        "created_at": "2024-01-01T00:00:00Z",
        "license": {"spdx_id": "MIT"},
        "language": "Python",
        "archived": False,
        "fork": False,
        "topics": [],
        "open_issues_count": 1,
        "owner": {"type": "User"},
    }


# the one tool that each source finds, by source name
FOUND = {
    "github-search": "o/from-github",
    "hn": "o/from-hn",
    "npm": "o/from-npm",
    "crates.io": "o/from-crates",
    "homebrew": "o/from-brew",
    "awesome": "o/from-list",
}
IN_CATALOG = "o/in-catalog"  # for a test that puts it into a local catalog
STARS = {name: 500 - 10 * place for place, name in enumerate((*FOUND.values(), IN_CATALOG))}


def _github(path: str, query: dict[str, list[str]]) -> object:
    if path == "/rate_limit":
        allowance = {"limit": 5000, "remaining": 5000, "reset": 4102444800}
        return {"resources": {"core": allowance, "search": {**allowance, "remaining": 30}}}
    if path == "/search/repositories":
        name = FOUND["github-search"]
        return {"items": [repo(name, f"{NEED} on GitHub", STARS[name])], "total_count": 1}
    if path.endswith("/readme"):
        return f"# Tools\n\n- [{NEED} listed](https://github.com/{FOUND['awesome']}) - {NEED}\n"
    name = path.removeprefix("/repos/")
    if name in STARS:
        return repo(name, NEED, STARS[name])
    return None


def _brew(path: str) -> object:
    if path.endswith("/formula.json"):
        home = f"https://github.com/{FOUND['homebrew']}"
        other = {"name": "chess", "desc": "a board game"}  # without it no word is rare
        return [{"name": "from-brew", "desc": NEED, "homepage": home, "urls": {}}, other]
    if path.endswith("/cask.json"):
        return []
    return {"items": []}


def _answer(url: str) -> object:
    """The body for an address (text or a JSON value), None for 404."""
    parts = urllib.parse.urlsplit(url)
    host, path = parts.hostname or "", parts.path
    if host == "api.github.com":
        return _github(path, urllib.parse.parse_qs(parts.query))
    if host == "hn.algolia.com":
        link = f"https://github.com/{FOUND['hn']}"
        return {"hits": [{"title": f"Show HN: {NEED}", "url": link, "points": 9}]}
    if host == "registry.npmjs.org" and path == "/-/v1/search":
        links = {"repository": f"https://github.com/{FOUND['npm']}"}
        package = {"name": "from-npm", "description": NEED, "links": links}
        return {"objects": [{"package": package, "downloads": {"monthly": 20000}}]}
    if host == "crates.io" and path == "/api/v1/crates":
        repository = f"https://github.com/{FOUND['crates.io']}"
        crate = {"name": "from-crates", "description": NEED, "repository": repository}
        return {"crates": [crate | {"recent_downloads": 90000}]}
    if host == "formulae.brew.sh":
        return _brew(path)
    return None


def empty(url: str) -> object:
    """A public web that finds nothing; the search allowance is still there to be read (without
    it the searches are spaced out and the test waits)."""
    if url.endswith("/rate_limit"):
        return _answer(url)
    return NOTHING


class FakeWeb:
    """Answers every request of a search. `down` holds pieces of addresses that answer 502,
    `answer` turns an address into its body (None: 404), `requests` keeps every address that was
    asked."""

    def __init__(self, down: tuple[str, ...] = ()) -> None:
        self.down = down
        self.answer: Callable[[str], object] = _answer
        self.requests: list[str] = []

    def open(self, request: urllib.request.Request, timeout: float = 0) -> io.BytesIO:
        url = request.full_url
        self.requests.append(url)
        if any(piece in url for piece in self.down):
            raise _http_error(url, 502, "Bad Gateway")
        body = self.answer(url)
        if body is None:
            raise _http_error(url, 404, "Not Found")
        text = body if isinstance(body, str) else json.dumps(body)
        return io.BytesIO(text.encode())


def _http_error(url: str, code: int, reason: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, reason, Message(), io.BytesIO(b""))
