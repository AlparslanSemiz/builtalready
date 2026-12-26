"""Real answers of the services, recorded once (`tests/data/pipeline`). The fixture
`recorded_network` in `conftest.py` installs them."""

import json
from collections.abc import Callable
from pathlib import Path

from builtalready.infra import net

SAMPLE = Path(__file__).parent / "data" / "pipeline"


def sample(name: str) -> str:
    return (SAMPLE / name).read_text(encoding="utf-8")


def answers(calls: list[str]) -> tuple[Callable[..., str], Callable[..., str]]:
    """Stand-ins for `remote_search.github` and `remote_search.fetch`; every path that is asked for
    joins `calls`."""

    def github(path, param=None, raw=False):
        calls.append(path)
        if path == "search/repositories":
            return sample("github_search.json")
        if path.endswith("/readme"):
            return sample("awesome.md")
        if path.count("/") == 2 and path != "repos/JeongJaeSoon/agent-guard":
            return json.dumps({"full_name": path.removeprefix("repos/")})  # repo exists, no metrics
        raise net.Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    def fetch(url, headers=None):
        calls.append(url)
        if url.startswith("https://hn.algolia.com/"):
            return sample("hn.json")
        if "Dicklesworthstone" in url:
            return sample("depsdev.json")
        raise net.Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    return github, fetch
