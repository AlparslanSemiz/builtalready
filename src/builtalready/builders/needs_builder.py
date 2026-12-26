"""Builds the need texts, how other people describe the tools: `builtalready build-needs`
(`sources.local.needs` reads the file).

The local catalog (`build-catalog`) and a complete hub index (`build-hubs`) must exist. Sources:
1. `awesome`: the hub index (awesome lists, best-of, fmhy, CNCF, Stack Exchange; the license is per
   hub in `hubs.toml`): name, description and section path of each repository row. This is read
   here, so nothing is downloaded twice.
2. `tldr`: the English pages of the tldr-pages release archive (CC BY 4.0).
3. `debian`: `Translation-en` and `Sources` of Debian sid (the license of a description is that of
   its package).

Downloads come from the official paths, with a plain client name and no identity or e-mail. They
are untrusted data: only parsed, no archive member is written to disk (path pattern and size
limit), and the compressed and unpacked sizes are limited.

Only repositories in the catalog are written; name, stars and language come from it. The raw parts
are collected in a temporary file that is deleted at the end: a half run is not resumed. The
result is written to a temporary file too and put in place when it is done."""

import argparse
import bz2
import contextlib
import lzma
import os
import pathlib
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime

from builtalready.builders import hub_indexing, needs_archive
from builtalready.core.texts import recipe_text
from builtalready.infra import build_lock
from builtalready.infra.net import Unavailable, fetch_bytes
from builtalready.sources.local import catalog as catalog_source
from builtalready.sources.local import hub_index, needs

TLDR = "https://github.com/tldr-pages/tldr/releases/latest/download/tldr.zip"
DEBIAN = "https://deb.debian.org/debian/dists/sid/main"
TRANSLATION = f"{DEBIAN}/i18n/Translation-en.bz2"  # the descriptions
SOURCE = f"{DEBIAN}/source/Sources.xz"  # which repository a package comes from
# a browser user agent gets 402
HEADERS = {"User-Agent": "need-index/1", "Accept": "application/json"}
ARCHIVE_MAX = 64 << 20  # bytes
RAW = """
CREATE TABLE raw(repo TEXT, source TEXT, part TEXT, UNIQUE(repo, source, part));
"""
INDEX_ROWS = (
    "SELECT s.repo, s.name, s.description, b.path FROM entry s JOIN section b ON b.id = s.section "
    "WHERE s.repo IS NOT NULL"
)
SCHEMA = """
CREATE TABLE text(id INTEGER PRIMARY KEY, catalog_id INT, name TEXT, source TEXT, text TEXT,
  stars INT, language TEXT);
CREATE VIRTUAL TABLE recipe USING fts5(text, content='text', content_rowid='id',
  tokenize='porter unicode61');
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""
MERGE = """
CREATE TEMP TABLE cat(key TEXT PRIMARY KEY, id INT, name TEXT, stars INT, language TEXT);
INSERT OR IGNORE INTO cat SELECT lower(name), id, name, stars, language FROM k.repo;
INSERT INTO text(catalog_id, name, source, text, stars, language)
  SELECT r.id, r.name, h.source, substr(group_concat(h.part, char(10) ORDER BY h.part), 1, 6000),
  r.stars, r.language FROM (
    SELECT repo, source, part, sum(length(part) + 1) OVER (PARTITION BY repo, source
      ORDER BY part ROWS UNBOUNDED PRECEDING) - length(part) - 1 AS head FROM y.raw
  ) h JOIN cat r ON r.key = h.repo WHERE h.head < 6000 GROUP BY h.repo, h.source;
CREATE INDEX text_name ON text(name);
INSERT INTO recipe(recipe) VALUES('rebuild');
INSERT INTO recipe(recipe) VALUES('optimize');
"""


def collect_from_index(raw: sqlite3.Connection, index: pathlib.Path) -> None:
    """Add the `awesome` recipe parts from the GitHub repository rows of the hub index.

    A part is the item name, the description, or one step of the section path (at most
    `recipe_text.CHUNK_MAX` characters each). Raise `SystemExit` if the index is missing or not
    indexed (no FTS: the build did not finish)."""
    if not index.is_file():
        raise SystemExit(f"no hub index ({index}); first run: builtalready build-hubs")
    with contextlib.closing(
        sqlite3.connect(f"{index.resolve().as_uri()}?mode=ro", uri=True)
    ) as hubs:
        if not hubs.execute("SELECT 1 FROM sqlite_master WHERE name = 'search'").fetchone():
            raise SystemExit(
                f"the hub index is incomplete: not indexed ({index}); first run: "
                "builtalready build-hubs (and give the index that it puts in place)"
            )
        raw.executemany("INSERT OR IGNORE INTO raw VALUES (?, 'awesome', ?)", _index_parts(hubs))


def _index_parts(hubs: sqlite3.Connection) -> Iterator[tuple[str, str]]:
    """Return (repository, part) for every non-empty part of the hub index rows."""
    for repo, name, description, path in hubs.execute(INDEX_ROWS):
        steps = (path or "").split(hub_indexing.SECTION_SEPARATOR)
        for part in (name, description, *steps):
            if part and part.strip():
                yield repo, part.strip()[: recipe_text.CHUNK_MAX]


def collect_debian(raw: sqlite3.Connection) -> dict[str, str]:
    """Add the long Debian descriptions to `raw`; return the binary package to repository map.

    The map is used to match tldr pages."""
    package_repos = recipe_text.pair_repos(
        needs_archive.unpack(
            fetch_bytes(SOURCE, HEADERS, ARCHIVE_MAX),
            lzma.LZMADecompressor(memlimit=needs_archive.XZ_MEMORY),
        )
    )
    translation = needs_archive.unpack(
        fetch_bytes(TRANSLATION, HEADERS, ARCHIVE_MAX), bz2.BZ2Decompressor()
    )
    recipes = (
        (repo, "debian", text)
        for repo, text in recipe_text.debian_recipes(translation, package_repos)
    )
    raw.executemany("INSERT OR IGNORE INTO raw VALUES (?, ?, ?)", recipes)
    return package_repos


def collect_tldr(raw: sqlite3.Connection, name_maps: list[dict[str, str]], data: bytes) -> None:
    """Add the tldr recipes to `raw` (matching: `recipe_text.tldr_repo`)."""
    for command, text in needs_archive.tldr_pages(data):
        link, recipe = recipe_text.tldr_page(text)
        if (repo := recipe_text.tldr_repo(command, link, name_maps)) and recipe:
            raw.execute("INSERT OR IGNORE INTO raw VALUES (?, 'tldr', ?)", (repo, recipe))


def brew_names(catalog: pathlib.Path) -> dict[str, str]:
    """Map the formula name to the repository (lower case) from the Homebrew text of the catalog.

    A formula that falls on two repositories is dropped."""
    formulas: dict[str, str | None] = {}
    with contextlib.closing(
        sqlite3.connect(f"{catalog.resolve().as_uri()}?mode=ro", uri=True)
    ) as connection:
        for name, brew in connection.execute(
            "SELECT name, brew FROM repo WHERE brew IS NOT NULL AND brew != ''"
        ):
            formula, repo = brew.split()[0], name.lower()
            formulas[formula] = repo if formulas.get(formula, repo) == repo else None
    return {formula: repo for formula, repo in formulas.items() if repo}


def write(output: pathlib.Path, raw: pathlib.Path, catalog: pathlib.Path, metadata: dict) -> int:
    """Join the parts of the raw file with the catalog and write them to an FTS5 file.

    It writes to a new exclusive temporary file in the same directory and ends with
    `Path.replace` (a rename: a link is not followed; if `output` is a link, the link is replaced
    and its target is not overwritten). Return the number of (repository, source) rows."""
    temp = _temp(output, ".tmp")
    try:
        with contextlib.closing(sqlite3.connect(temp.resolve().as_uri(), uri=True)) as connection:
            connection.executescript(SCHEMA)
            connection.execute("ATTACH DATABASE ? AS y", (f"{raw.resolve().as_uri()}?mode=ro",))
            connection.execute("ATTACH DATABASE ? AS k", (f"{catalog.resolve().as_uri()}?mode=ro",))
            connection.executescript(MERGE)
            connection.executemany("INSERT INTO meta VALUES (?, ?)", sorted(metadata.items()))
            connection.commit()
            count = connection.execute("SELECT count(*) FROM text").fetchone()[0]
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    return count


def _temp(output: pathlib.Path, suffix: str) -> pathlib.Path:
    """Create a new exclusive temporary file next to the output (`.<name>.<random><suffix>`)."""
    handle, name = tempfile.mkstemp(dir=output.parent, prefix=f".{output.name}.", suffix=suffix)
    os.close(handle)
    return pathlib.Path(name)


def build(output: pathlib.Path, catalog: pathlib.Path, index: pathlib.Path) -> str:
    """Collect (in a temporary raw file), join and write; return the summary line."""
    if not catalog.is_file():
        raise SystemExit(f"no catalog ({catalog}); first run: builtalready build-catalog")
    output.parent.mkdir(parents=True, exist_ok=True)
    raw_file = _temp(output, ".raw")
    try:
        with contextlib.closing(sqlite3.connect(raw_file)) as raw:
            raw.executescript(RAW)
            collect_from_index(raw, index)
            package_repos = collect_debian(raw)
            collect_tldr(
                raw, [package_repos, brew_names(catalog)], fetch_bytes(TLDR, HEADERS, ARCHIVE_MAX)
            )
            raw.commit()
        today = datetime.now(UTC).date().isoformat()
        count = write(output, raw_file, catalog, {"attribution": needs.ATTRIBUTION, "date": today})
    finally:
        raw_file.unlink(missing_ok=True)
    return f"{output}: {count} (repository, source) rows"


def main(argv: list[str] | None = None) -> None:
    """Command line: collect, join, write; print the attribution and license note."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-needs", description="Build the need texts."
    )
    parser.add_argument("--output", type=pathlib.Path, default=needs.needs_path())
    parser.add_argument("--catalog", type=pathlib.Path, default=catalog_source.catalog_path())
    parser.add_argument("--index", type=pathlib.Path, default=hub_index.index_path())
    args = parser.parse_args(argv)
    try:
        with build_lock.only_one(args.output):
            print(build(args.output, args.catalog, args.index))
    except Unavailable as error:
        sys.exit(f"download failed: {error}; run the same command again")
    print(
        f"Attribution and licenses: {needs.ATTRIBUTION}. "
        "The file stays on this machine and is not redistributed."
    )


if __name__ == "__main__":
    main()
