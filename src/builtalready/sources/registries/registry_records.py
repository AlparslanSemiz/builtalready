"""Records of the registries that deps.dev does not know (network): Packagist, Hex and pub.dev.

Each reader returns the newest version in the shape of a deps.dev version record, so the rules of
`ownership` work unchanged: `publishedAt`, `relatedProjects` (the GitHub repositories the
record names, never signed),
`firstPublishedAt` and `status` (`retired` or `discontinued`, if the registry says so).
An unknown package, or one without a release, gives an empty record; an answer of another shape
is `Unavailable`. Every address is read once per run."""

import urllib.parse
from collections.abc import Callable, Iterable
from typing import Any

from builtalready.core.texts import github_urls
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.enrich import is_not_found


def packagist(name: str) -> dict[str, Any]:
    """The newest version of a PHP package (Packagist answers with the name in lower case)."""
    name = name.lower()
    data = _read(f"https://repo.packagist.org/p2/{name}.json")
    versions = _dicts(_shape(data.get("packages"), dict).get(name))
    newest = next(iter(versions), {})
    record = _record(newest.get("time"), [_shape(newest.get("source"), dict).get("url")])
    return record | _first(version.get("time") for version in versions)


def hex_package(name: str) -> dict[str, Any]:
    """The latest stable version of an Elixir or Erlang package; `retired` only if that version
    is retired (old versions often are)."""
    data = _read(f"https://hex.pm/api/packages/{urllib.parse.quote(name, safe='')}")
    if not data:
        return {}
    version = data.get("latest_stable_version") or data.get("latest_version")
    releases = _dicts(data.get("releases"))
    release = next((r for r in releases if version and r.get("version") == version), None)
    if release is None:
        return {}  # nothing to install
    links = _shape(_shape(data.get("meta"), dict).get("links"), dict).values()
    retired = version in _shape(data.get("retirements"), dict)
    record = _record(release.get("inserted_at"), links, "retired" if retired else None)
    return record | _first(entry.get("inserted_at") for entry in releases)


def pub_package(name: str) -> dict[str, Any]:
    """The latest version of a Dart or Flutter package; its repository may be a folder of a
    monorepo (`…/tree/master/pkgs/http`)."""
    data = _read(f"https://pub.dev/api/packages/{urllib.parse.quote(name, safe='')}")
    if not data:
        return {}
    latest = _shape(data.get("latest"), dict)
    spec = _shape(latest.get("pubspec"), dict)
    if not latest.get("version"):
        return {}  # nothing to install
    status = "discontinued" if data.get("isDiscontinued") is True else None
    record = _record(
        latest.get("published"), [spec.get("repository"), spec.get("homepage")], status
    )
    return record | _first(entry.get("published") for entry in _dicts(data.get("versions")))


def _first(dates: Iterable[object]) -> dict[str, str]:
    """`firstPublishedAt`, the oldest of the dates (ISO texts); empty without one."""
    known = [date for date in dates if isinstance(date, str) and date]
    return {"firstPublishedAt": min(known)} if known else {}


def _named(registry: str, reader: Callable[[str], dict[str, Any]]) -> Callable[[str], dict]:
    """The reader, whose failure names the registry (one line in `unavailable`)."""

    def read(name: str) -> dict[str, Any]:
        try:
            return reader(name)
        except Unavailable as error:
            raise Unavailable(f"{registry}: {error}", error.wait, error.http) from error

    return read


READERS: dict[str, Callable[[str], dict[str, Any]]] = {
    "packagist": _named("packagist.org", packagist),
    "hex": _named("hex.pm", hex_package),
    "pub": _named("pub.dev", pub_package),
}


def _read(address: str) -> dict[str, Any]:
    try:
        return read_json(remote_search.read_https(address))
    except Unavailable as error:
        if is_not_found(error):
            return {}
        raise


def _shape(value: Any, kind: type) -> Any:  # a part of the JSON answer
    """The part if it has the expected kind (`dict` or `list`; missing is empty), else
    `Unavailable`, so that one malformed answer does not stop the other registries."""
    if value is None:
        return kind()
    if not isinstance(value, kind):
        raise Unavailable(f"unexpected answer: {kind.__name__} expected")
    return value


def _dicts(value: Any) -> list[dict[str, Any]]:  # a part of the JSON answer
    """A list of objects (missing is empty), else `Unavailable`."""
    entries = _shape(value, list)
    if not all(isinstance(entry, dict) for entry in entries):
        raise Unavailable("unexpected answer: list of objects expected")
    return entries


def _record(published: object, addresses: Iterable[object], status: str | None = None) -> dict:
    repos = dict.fromkeys(filter(None, map(github_urls.github_repo, addresses)))
    projects = [{"projectKey": {"id": f"github.com/{repo}"}} for repo in repos]
    return {"publishedAt": published, "relatedProjects": projects} | (
        {"status": status} if status else {}
    )
