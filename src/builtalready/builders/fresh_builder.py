"""The fresh catalog (`builtalready build-fresh-catalog`) holds repositories with at least 10
stars that the frozen catalog lacks (small tools born or grown after the dump, and the small
ones of the dump), in the same schema at `catalog.fresh_path()`. The rule of the dump holds for
both parts: under `repositories.MAIN_STARS` stars only with a push since
`repositories.SMALL_SINCE` (the 395,114 older rows of this source held none of the accepted tools
of the exams). Source: the public read-only ClickHouse playground (`play`, no key), table
`github_repos_history`, timed snapshots of GitHub repository metadata (since 2024-06); the last
snapshot of each repository counts. It is read through `infra.net` in `FRESH_CHUNK` gzip TSV parts
split by name hash (about 1 minute, 70 MB). It is rebuilt completely every week, not
incrementally; `meta.last_snapshot` tells how fresh the source is."""

import argparse
import pathlib
import urllib.parse
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime

from builtalready.builders import catalog_builder, repositories
from builtalready.infra import paths
from builtalready.infra.net import Unavailable, fetch_bytes
from builtalready.sources import catalog

FRESH_ADDRESS = "https://play.clickhouse.com/?user=play&enable_http_compression=1&query="
FRESH_THRESHOLD, FRESH_CHUNK = 10, 8  # minimum stars; number of parts
FRESH_MAX, FRESH_ENABLED = 64 << 20, 256 << 20  # bytes of a part: compressed, unpacked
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

    A repository in `seen` (the catalog, an earlier row) and a malformed line are skipped. The
    latest snapshot time goes to `metadata["last_snapshot"]` (`write` stores it after the rows)."""
    for cells in (row.split("\t") for row in text.splitlines()):
        if len(cells) != 9 or not cells[3].isdigit() or cells[0].lower() in seen:
            continue
        seen.add(cells[0].lower())
        name, description, topics, stars, license_key, language, push, archived, snapshot = cells
        metadata["last_snapshot"] = max(metadata.get("last_snapshot", ""), snapshot)
        yield name, description, topics, int(stars), license_key, language, push, archived == "1"


def _fresh_part(part: int, threshold: int) -> str:
    """Return the TSV body of one part, unpacked."""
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
        # gzip, unpacked with a limit: a compression bomb cannot eat memory
        decoder = zlib.decompressobj(wbits=31)
        body = decoder.decompress(body, FRESH_ENABLED)
        if decoder.unconsumed_tail:
            raise Unavailable(f"unpacked fresh catalog part exceeds {FRESH_ENABLED >> 20} MB")
    return body.decode("utf-8", "replace")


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
    count = catalog_builder.write(args.output, ((i, *row) for i, row in rows), {}, metadata)
    print(
        f"{args.output}: {count} repositories "
        f"(latest snapshot of the source {metadata.get('last_snapshot', '?')})"
    )


if __name__ == "__main__":
    main()
