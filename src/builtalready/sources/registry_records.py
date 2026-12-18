"""Records of the registries that deps.dev does not know (network): Packagist, Hex and pub.dev.

Each reader returns the newest version in the shape of a deps.dev version record, so the rules of
`core.ownership` work unchanged: `publishedAt`, `relatedProjects` (the GitHub repositories the
record names, never signed) and `status` (`retired` or `discontinued`, if the registry says so).
An unknown package gives an empty record; every address is read once per run."""

import urllib.parse
from collections.abc import Callable, Iterable
from typing import Any

from builtalready.core import github_urls
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.enrich import is_not_found


def packagist(name: str) -> dict[str, Any]:
    """The newest version of a PHP package."""
    data = _read(f"https://repo.packagist.org/p2/{name}.json")
    newest = next(iter((data.get("packages") or {}).get(name) or []), {})
    return _record(newest.get("time"), [(newest.get("source") or {}).get("url")])


def hex_package(name: str) -> dict[str, Any]:
    """The latest stable version of an Elixir or Erlang package; `retired` only if that version
    is retired (old versions often are)."""
    data = _read(f"https://hex.pm/api/packages/{urllib.parse.quote(name, safe='')}")
    if not data:
        return {}
    version = data.get("latest_stable_version") or data.get("latest_version")
    release = next((r for r in data.get("releases") or [] if r.get("version") == version), {})
    links = ((data.get("meta") or {}).get("links") or {}).values()
    retired = version is not None and version in (data.get("retirements") or {})
    return _record(release.get("inserted_at"), links, "retired" if retired else None)


def pub_package(name: str) -> dict[str, Any]:
    """The latest version of a Dart or Flutter package; its repository may be a folder of a
    monorepo (`…/tree/master/pkgs/http`)."""
    data = _read(f"https://pub.dev/api/packages/{urllib.parse.quote(name, safe='')}")
    if not data:
        return {}
    latest = data.get("latest") or {}
    spec = latest.get("pubspec") or {}
    status = "discontinued" if data.get("isDiscontinued") is True else None
    return _record(latest.get("published"), [spec.get("repository"), spec.get("homepage")], status)


READERS: dict[str, Callable[[str], dict[str, Any]]] = {
    "packagist": packagist,
    "hex": hex_package,
    "pub": pub_package,
}


def _read(address: str) -> dict[str, Any]:
    try:
        return read_json(remote_search.read_https(address))
    except Unavailable as error:
        if is_not_found(error):
            return {}
        raise


def _record(published: object, addresses: Iterable[object], status: str | None = None) -> dict:
    repos = dict.fromkeys(filter(None, map(github_urls.github_repo, addresses)))
    projects = [{"projectKey": {"id": f"github.com/{repo}"}} for repo in repos]
    return {"publishedAt": published, "relatedProjects": projects} | (
        {"status": status} if status else {}
    )
