"""Builds the embedding index (`builtalready build-embeddings`).

It embeds the catalog rows with at least the threshold in stars that the index lacks (`embeddings`),
in parts of `CHUNK` rows. Each part is written to a temporary file and moved into place, so an
interrupted run resumes where it stopped. A document is the name, description, topics and Homebrew
description (at most `CHARS` characters). On an M1 a part takes about 50 s and 500 MB of memory.
The model downloads from Hugging Face on first use with fastembed's own client, outside
`infra.net`; this happens only in this hand command, on the machine where the index is built."""

import argparse
import contextlib
import re
import time

from builtalready.sources import embedding_worker, embeddings
from builtalready.sources.embedding_worker import np

CHUNK, CHARS = 8192, 256
DOCUMENTS = (
    "SELECT id, name, description, topics, brew, stars FROM repo WHERE stars >= ? ORDER BY id"
)


def document(name: str, description: str | None, topics: str | None, brew: str | None) -> str:
    """Return the text to embed: the name (separators as spaces), description, topics and Homebrew
    description."""
    chunks = (re.sub(r"[/_\-.]", " ", name), description, (topics or "").replace("-", " "), brew)
    return " ".join(p for p in chunks if p)[:CHARS]


def missing(threshold: int, existing: set[int]) -> list[tuple]:
    """Return the catalog rows with at least `threshold` stars that are not in the index, by id."""
    with contextlib.closing(embeddings.catalog()) as catalog:
        return [r for r in catalog.execute(DOCUMENTS, (threshold,)) if r[0] not in existing]


def main(argv: list[str] | None = None) -> None:
    """Command line: embed the missing rows part by part."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-embeddings", description="Build the embedding index."
    )
    parser.add_argument("--threshold", type=int, default=50, help="minimum stars")
    arg = parser.parse_args(argv)
    encode = embedding_worker.encoder()  # first: says so if the `embeddings` extra is missing
    index, started = embeddings.embeddings_path(), time.monotonic()
    index.mkdir(parents=True, exist_ok=True)
    parts = sorted(index.glob("p-[0-9]*.npz"))
    existing = {int(i) for p in parts for i in np.load(p)["id"]}
    rows = missing(arg.threshold, existing)
    number = len(parts)
    for start in range(0, len(rows), CHUNK):
        chunk = rows[start : start + CHUNK]
        vectors = encode([document(*r[1:5]) for r in chunk]).astype(np.float16)
        temp = index / f"p-{number:04d}.partial.npz"
        np.savez(
            temp,
            vectors=vectors,
            id=np.array([r[0] for r in chunk], np.int32),
            stars=np.array([r[5] for r in chunk], np.int32),
        )
        temp.rename(index / f"p-{number:04d}.npz")
        number += 1
        print(
            f"embeddings: {start + len(chunk)}/{len(rows)} · {time.monotonic() - started:.0f} s",
            flush=True,
        )
    print(f"{index}: {len(existing) + len(rows)} documents")


if __name__ == "__main__":
    main()
