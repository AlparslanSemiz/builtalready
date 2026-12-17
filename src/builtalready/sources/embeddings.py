"""Embedding channel (optional, `--deep` only). `bge-small-en` embeddings of the catalog (50+ stars)
sit in chunk files under `embeddings_path()` (`p-NNNN.npz`: 8-bit `vectors` with their `scale`, `id`
catalog row, `stars`). `builtalready.builders.embedding_builder` builds them; the search runs in a
separate process (`embedding_worker`). Without an index the channel stays closed (`is_enabled`; same
result as without embeddings). With an index but without the package, or if the search fails,
`NotApplicable` is raised and the caller writes the reason. Measured: on the less-known set the
judge pool held 11 instead of 7 correct answers (of 40 rows), on one layer of the validation set 13
instead of 11; the other sets did not change."""

import contextlib
import pathlib
import sqlite3
import sys

from builtalready.infra import paths
from builtalready.infra.net import NotApplicable, Unavailable, read_json
from builtalready.infra.process import ProcessError, ProcessTimeout, run
from builtalready.sources import catalog as catalog_source

TIMEOUT = 60  # seconds for the search process; loading index and model takes about 3-5 s


def embeddings_path() -> pathlib.Path:
    """Directory of the index parts (`p-*.npz`) and the model (`model/`)."""
    return paths.FILES["embeddings"].path()


def is_enabled() -> bool:
    """Is there an embedding index on this machine (a chunk file)? If not, the channel never opens
    and the result is the same as without embeddings. With an index but without the package or the
    model, `NotApplicable` is raised (the reason is written)."""
    return any(embeddings_path().glob("p-[0-9]*.npz"))


def search(query: str, max_: int) -> list[int]:
    """Answer of `embedding_worker` in its own process: catalog row numbers, best first."""
    command = [
        sys.executable,
        "-m",
        "builtalready",
        "embedding-search",
        f"--max={max_}",
        "--",
        query,
    ]
    try:
        return [int(row) for row in read_json(run(command, timeout=TIMEOUT), kind=list)]
    except (ProcessError, ProcessTimeout, Unavailable) as error:
        lines = str(
            getattr(error, "stderr", None) or "the embedding search did not answer"
        ).splitlines()
        raise NotApplicable(lines[-1][:120]) from error


ROW = (  # the columns that `catalog.catalog_candidate` expects
    "SELECT name, description, topics, brew, stars, license, language, pushed_at, archived "
    "FROM repo WHERE id = ?"
)


def catalog() -> sqlite3.Connection:
    """The catalog, read-only (`catalog.catalog_path`); a missing file raises `NotApplicable`."""
    path = catalog_source.catalog_path()
    if not path.is_file():
        raise NotApplicable(f"no catalog on this machine ({path})")
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def scan(query: str, max_: int) -> list:
    """Channel list: the first candidates of the embedding search, from their catalog rows."""
    ids = search(query, max_)
    with contextlib.closing(catalog()) as connection:
        rows = [row for row_id in ids for row in connection.execute(ROW, (row_id,)).fetchall()]
    candidates = (catalog_source.catalog_candidate(row, rank) for rank, row in enumerate(rows, 1))
    return [candidate for candidate in candidates if candidate]
