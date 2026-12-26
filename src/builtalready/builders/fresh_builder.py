"""Builds the fresh catalog, the small and young tools: `builtalready build-fresh-catalog`.

It holds the repositories with at least `FRESH_THRESHOLD` stars that the frozen catalog lacks:
those born or grown after the dump, and the small ones of the dump. The schema is that of the
catalog, the file is `catalog.fresh_path()`.

- Under `repositories.MAIN_STARS` stars a repository needs a push since `repositories.SMALL_SINCE`,
  as in the dump: the 395,114 older rows of this source held none of the accepted tools of the
  exams.
- Source: the public read-only ClickHouse playground (`play`, no key), table
  `github_repos_history`: timed snapshots of GitHub repository metadata since 2024-06. The last
  snapshot of each repository counts.
- It is read through `infra.net` in `FRESH_CHUNK` gzip TSV parts split by name hash (about 1
  minute, 70 MB), and rebuilt completely every week, not incrementally. `meta.last_snapshot` tells
  how fresh the source is."""

import argparse
import pathlib
import urllib.parse
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime

from builtalready.builders import catalog_builder, repositories
from builtalready.infra import build_lock, paths
from builtalready.infra.net import Unavailable, fetch_bytes
from builtalready.sources.local import catalog

FRESH_ADDRESS = "https://play.clickhouse.com/?user=play&enable_http_compression=1&query="
FRESH_THRESHOLD = 10  # minimum stars
FRESH_CHUNK = 8  # number of parts
FRESH_MAX = 64 << 20  # bytes of a compressed part
UNPACKED_MAX = 256 << 20  # bytes of an unpacked part
# Threshold, part and push rule come from code. TSVRaw has no escapes, so tabs and newlines are
# removed from the text. Aliases: d description, k topics, y stars, l license, lang language,
# p push date, a archived, f fork, z snapshot time.
FRESH_QUERY = (
    "SELECT full_name, substring(replaceRegexpAll(d, '[\t\n\r]', ' '), 1, 300), "
    "replaceRegexpAll(arrayStringConcat(k, ' '), '[\t\n\r]', ' '), y, l, lang, toString(p), "
    "toUInt8(a), toString(z) FROM (SELECT full_name, argMax(description, time) d, "
    "argMax(topics, time) k, argMax(stargazers_count, time) y, argMax(license_key, time) l, "
    "argMax(language, time) lang, toDate(argMax(pushed_at, time)) p, argMax(archived, time) a, "
    "argMax(fork, time) f, max(time) z FROM github_repos_history "
    "WHERE cityHash64(full_name) % {chunk_count} = {chunk} GROUP BY full_name) "
    "WHERE y >= {threshold} AND NOT f "
    "AND (y >= {main_stars} OR p >= '{since}') FORMAT TSVRaw"
)


def fresh_rows(text: str, seen: set[str], metadata: dict[str, str]) -> Iterator[tuple]:
    """Turn TSV lines into catalog rows (name, description, topics, stars, license, language, push,
    archived).

    A repository in `seen` (the catalog, an earlier row) is skipped. A malformed line raises
    `Unavailable`: the query cannot produce one, so it is an error text or a cut answer. The
    latest snapshot time goes to `metadata["last_snapshot"]` (`catalog_builder` stores it after the
    rows)."""
    # only "\n" ends a row: `splitlines` would also cut a description at a U+2028 or a form feed
    for cells in (row.split("\t") for row in text.removesuffix("\n").split("\n")):
        if not _is_row(cells):
            raise Unavailable(f"the fresh catalog source sent a broken row: {cells[-1][:80]}")
        if cells[0].lower() in seen:
            continue
        seen.add(cells[0].lower())
        name, description, topics, stars, license_key, language, push, archived, snapshot = cells
        metadata["last_snapshot"] = max(metadata.get("last_snapshot", ""), snapshot)
        yield name, description, topics, int(stars), license_key, language, push, archived == "1"


def _is_row(cells: list[str]) -> bool:
    """Nine cells, with a number of stars and a snapshot time."""
    if len(cells) != 9 or not cells[3].isdigit():
        return False
    try:
        return bool(datetime.fromisoformat(cells[8]))
    except ValueError:
        return False


def _fresh_part(part: int, threshold: int) -> str:
    """Return the TSV body of one part, unpacked. A cut or empty one raises `Unavailable`, so it
    never replaces the catalog that is there."""
    query = FRESH_QUERY.format(
        chunk_count=FRESH_CHUNK,
        chunk=int(part),
        threshold=int(threshold),
        main_stars=repositories.MAIN_STARS,
        since=repositories.SMALL_SINCE,
    )
    address = FRESH_ADDRESS + urllib.parse.quote(query)
    body = fetch_bytes(address, {"Accept-Encoding": "gzip"}, FRESH_MAX)
    if body[:2] == b"\x1f\x8b":
        body = _unpack(body, part)
    if not body.endswith(b"\n"):  # every row ends with one
        raise Unavailable(f"fresh catalog part {part} is {'cut' if body else 'empty'}")
    return body.decode("utf-8", "replace")


def _unpack(body: bytes, part: int) -> bytes:
    """Unpack every gzip member of the answer. The limit holds for their sum: a compression bomb
    cannot eat memory. A cut or damaged member raises `Unavailable`."""
    text = b""
    while body:
        decoder = zlib.decompressobj(wbits=31)
        try:
            text += decoder.decompress(body, UNPACKED_MAX + 1 - len(text))
        except zlib.error as error:
            raise Unavailable(f"fresh catalog part {part} is damaged") from error
        if len(text) > UNPACKED_MAX:
            raise Unavailable(f"unpacked fresh catalog part exceeds {UNPACKED_MAX >> 20} MB")
        if not decoder.eof:
            raise Unavailable(f"fresh catalog part {part} is cut")
        body = decoder.unused_data
    return text


def _rows(threshold: int, metadata: dict[str, str]) -> Iterator[tuple]:
    """The rows of the source, then the small repositories of the frozen dump, if its file is
    there (a newer row of the same repository came first)."""
    seen = catalog.names()
    for part in range(FRESH_CHUNK):
        yield from fresh_rows(_fresh_part(part, threshold), seen, metadata)
    dump = paths.FILES["repositories"].path()
    if dump.is_file():
        for _, name, *row in repositories.rows(dump, main_part=False):
            if name.lower() not in seen:
                yield name, *row


def main(argv: list[str] | None = None) -> None:
    """Command line (`builtalready build-fresh-catalog`): download the parts, write the repositories
    that the catalog lacks."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-fresh-catalog", description="Build the fresh catalog."
    )
    parser.add_argument("--threshold", type=int, default=FRESH_THRESHOLD, help="minimum stars")
    parser.add_argument("--output", type=pathlib.Path, default=catalog.fresh_path())
    args = parser.parse_args(argv)
    metadata = {
        "sources": catalog.FRESH_ATTRIBUTION,
        "url": FRESH_ADDRESS,
        "threshold": str(args.threshold),
    }
    metadata["date"] = datetime.now(UTC).date().isoformat()
    rows = enumerate(_rows(args.threshold, metadata), 1)
    with build_lock.only_one(args.output):  # taken before the download: `rows` is lazy
        count = catalog_builder.write(args.output, ((i, *row) for i, row in rows), {}, metadata)
    print(
        f"{args.output}: {count} repositories "
        f"(latest snapshot of the source {metadata.get('last_snapshot', '?')})"
    )


if __name__ == "__main__":
    main()
