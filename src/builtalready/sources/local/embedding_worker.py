"""Embedding search (`builtalready embedding-search`; a deep search runs `embeddings.scan` in this
separate process). The index and the model load only here (about 0.9 GB) and the memory is freed
when the process ends, so the quick search never imports numpy or fastembed. The query is a coarse
scan: cosine + `BETA` * log10(stars + 10). The output is a JSON list of catalog row numbers. The
package is optional (`builtalready[embeddings]`); if it or the index is missing, the reason goes to
stderr and the exit code is 1."""

import argparse
import functools
import json
import pathlib
import sys
from collections.abc import Callable
from typing import Any

from builtalready.infra import errors
from builtalready.infra.net import NotApplicable
from builtalready.sources.local import embeddings

try:  # both come with the `embeddings` extra; `encoder` says so when they are missing
    import numpy
except ImportError:
    numpy = None
try:
    import fastembed
except ImportError:
    fastembed = None
np: Any = numpy

MODEL = "BAAI/bge-small-en-v1.5"
PREFIX = "Represent this sentence for searching relevant passages: "
BETA = 0.03  # weight of log10(stars + 10) next to the cosine
CHUNK = 50_000  # vectors scored at once
Encode = Callable[[list[str]], Any]  # texts -> (n, dimensions) unit vectors


def pack(vectors: Any) -> tuple[Any, Any]:
    """(8-bit vectors, scale per row): half the size of 16-bit numbers. Measured on 76 needs: the
    same first row every time, 98 % of the same first 40 rows."""
    scale = np.maximum(np.abs(vectors).max(axis=1), 1e-9).astype(np.float32) / 127
    return np.round(vectors / scale[:, None]).astype(np.int8), scale


@functools.cache
def encoder() -> Encode:
    """The fastembed encoder; `NotApplicable` if the package is missing."""
    if fastembed is None or np is None:
        command = errors.install_command("embeddings")
        raise NotApplicable(f"fastembed is not installed; install it with: {command}")
    embedder = fastembed.TextEmbedding(
        MODEL, cache_dir=str(embeddings.embeddings_path() / "model"), threads=4
    )

    def encode(texts: list[str]) -> Any:
        vectors = np.stack(list(embedder.embed(texts, batch_size=64))).astype(np.float32)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)

    return encode


@functools.cache
def index(path: pathlib.Path) -> tuple[list[tuple[Any, Any]], Any, Any]:
    """([(8-bit vectors, scale)], catalog row numbers, log10(stars + 10)); no part raises
    `NotApplicable`."""
    files = embeddings.parts(path)
    if not files:
        raise NotApplicable(
            f"no embedding index on this machine ({path}; build it: builtalready build-embeddings)"
        )
    archives = [np.load(file) for file in files]
    ids = np.concatenate([archive["id"] for archive in archives])
    stars = np.concatenate([archive["stars"] for archive in archives]).astype(np.float32)
    vectors = [(archive["vectors"], _scale(archive)) for archive in archives]
    return vectors, ids, np.log10(stars + 10)


def _scale(archive: Any) -> Any:
    """The scale per row; ones for a part with 16-bit numbers (an index from before 0.7.0)."""
    return archive["scale"] if "scale" in archive else np.ones(len(archive["id"]), np.float32)


def search(query: str, limit: int, encode: Encode | None = None) -> list[int]:
    """Row numbers of the `limit` best-scoring catalog rows, best first."""
    vectors, ids, log_stars = index(embeddings.embeddings_path())
    query_vector = (encode or encoder())([PREFIX + query])[0]
    block_scores = [
        (part[start : start + CHUNK].astype(np.float32) @ query_vector)
        * scale[start : start + CHUNK]
        for part, scale in vectors
        for start in range(0, len(part), CHUNK)
    ]
    row_scores = np.concatenate(block_scores) + BETA * log_stars
    best = np.argsort(-row_scores)[:limit]
    return [int(ids[i]) for i in best]


def main(argv: list[str] | None = None) -> None:
    """Command line: the catalog rows nearest to the query."""
    parser = argparse.ArgumentParser(
        prog="builtalready embedding-search", description="Embedding search (internal command)."
    )
    parser.add_argument("query")
    parser.add_argument("--max", type=int, default=35)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(search(args.query, args.max)))
    except NotApplicable as error:
        sys.exit(str(error))
