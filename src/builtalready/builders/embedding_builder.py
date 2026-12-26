"""Builds the embedding index (`builtalready build-embeddings`).

An empty index is downloaded (`builders.release`, 228 MB) instead of computed (about 80 minutes on
an M1). Then the catalog rows with at least the threshold in stars that the index lacks are
embedded (`embeddings`), in parts of `CHUNK` rows. Each part is written to a temporary file and
moved into place, so an interrupted run resumes where it stopped. A document is the name,
description, topics and Homebrew description (at most `CHARS` characters). On an M1 a part takes
about 50 s and 500 MB of memory. The model downloads from Hugging Face on first use with
fastembed's own client, outside `infra.net`; this happens only in this hand command, on the
machine where the index is built."""

import argparse
import contextlib
import pathlib
import re
import shutil
import tarfile
import time
from collections.abc import Callable
from typing import Any, NamedTuple

from builtalready.builders import release
from builtalready.infra import build_lock
from builtalready.infra.net import Unavailable
from builtalready.sources.local import embedding_worker, embeddings
from builtalready.sources.local.embedding_worker import np

CHUNK, CHARS = 8192, 256
ARCHIVE = "download.tar.gz"  # in the index; there only until its parts are in place
DOCUMENTS = (
    "SELECT id, name, description, topics, brew, stars FROM repo WHERE stars >= ? ORDER BY id"
)


class CatalogRow(NamedTuple):
    """A row of `DOCUMENTS`."""

    id: int
    name: str
    description: str | None
    topics: str | None
    brew: str | None
    stars: int


def document(name: str, description: str | None, topics: str | None, brew: str | None) -> str:
    """Return the text to embed: the name (separators as spaces), description, topics and Homebrew
    description."""
    pieces = (re.sub(r"[/_\-.]", " ", name), description, (topics or "").replace("-", " "), brew)
    return " ".join(piece for piece in pieces if piece)[:CHARS]


def missing(threshold: int, indexed: set[int]) -> list[CatalogRow]:
    """Return the catalog rows with at least `threshold` stars that are not in the index, by id."""
    with contextlib.closing(embeddings.catalog()) as catalog:
        rows = (CatalogRow(*row) for row in catalog.execute(DOCUMENTS, (threshold,)))
        return [row for row in rows if row.id not in indexed]


def download(index: pathlib.Path) -> None:
    """Put the published parts into the empty index; without a download it is computed. The parts
    are unpacked in a folder of their own, and the archive goes last: while it is there, the next
    run unpacks it again (an interrupted run can have left only some of the parts)."""
    archive, unpacked = index / ARCHIVE, index / "unpacking"
    if not archive.exists():
        try:
            release.fetch(release.EMBEDDINGS, archive)
        except Unavailable as error:
            print(f"embeddings: no download ({error}); computing them takes about 80 minutes")
            return
    with tarfile.open(archive) as tar:
        tar.extractall(unpacked, filter="data")
    for part in unpacked.glob("p-*.npz"):
        part.replace(index / part.name)
    shutil.rmtree(unpacked)
    archive.unlink()


def shrink(part: pathlib.Path) -> None:
    """Rewrite a part with 16-bit numbers (an index from before 0.7.0) with 8-bit ones."""
    with np.load(part) as old:
        if "scale" in old:
            return
        vectors, ids, stars = old["vectors"].astype(np.float32), old["id"], old["stars"]
    save(part, vectors, ids, stars)


def save(part: pathlib.Path, vectors: Any, ids: Any, stars: Any) -> None:
    """Write a part to a temporary file and move it into place."""
    packed, scale = embedding_worker.pack(vectors)
    temp = part.with_name(f"partial-{part.name}")  # no name that the search reads as a part
    np.savez(temp, vectors=packed, scale=scale, id=ids, stars=stars)
    temp.replace(part)


def main(argv: list[str] | None = None) -> None:
    """Command line: embed the missing rows part by part."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-embeddings", description="Build the embedding index."
    )
    parser.add_argument("--threshold", type=int, default=50, help="minimum stars")
    args = parser.parse_args(argv)
    encode = embedding_worker.encoder()  # first: says so if the `embeddings` extra is missing
    index = embeddings.embeddings_path()
    with build_lock.only_one(index):
        build(index, args.threshold, encode)


def build(index: pathlib.Path, threshold: int, encode: Callable[[list[str]], Any]) -> None:
    """Download the parts into an empty index, then embed what is missing."""
    started = time.monotonic()
    index.mkdir(parents=True, exist_ok=True)
    if (index / ARCHIVE).exists() or not embeddings.parts(index):
        download(index)
    parts = embeddings.parts(index)
    for part in parts:
        shrink(part)
    indexed = {int(doc_id) for part in parts for doc_id in np.load(part)["id"]}
    rows = missing(threshold, indexed)
    number = len(parts)
    for start in range(0, len(rows), CHUNK):
        chunk = rows[start : start + CHUNK]
        ids = np.array([row.id for row in chunk], np.int32)
        stars = np.array([row.stars for row in chunk], np.int32)
        texts = [document(row.name, row.description, row.topics, row.brew) for row in chunk]
        vectors = encode(texts)
        save(index / f"p-{number:04d}.npz", vectors, ids, stars)
        number += 1
        print(
            f"embeddings: {start + len(chunk)}/{len(rows)} · {time.monotonic() - started:.0f} s",
            flush=True,
        )
    print(f"{index}: {len(indexed) + len(rows)} documents")


if __name__ == "__main__":
    main()
