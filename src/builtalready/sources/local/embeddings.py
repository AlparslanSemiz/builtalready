"""Embedding channel (optional): finds catalog repositories by meaning instead of words.

It adds candidates to the pool that the model checks in a quick search, takes the model's place when
none is free, and adds candidates for the judge in a deep search. Measured: on the less-known set
the judge pool held 11 instead of 7 correct answers (of 40 rows), on one layer of the validation set
13 instead of 11; the other sets did not change.

The index is a directory of chunk files (`embeddings_path()`, `p-NNNN.npz`) with `bge-small-en`
embeddings of the catalog (50+ stars): 8-bit `vectors` with their `scale`, `id` (catalog row) and
`stars`. `builtalready.builders.embedding_builder` builds it; the search runs in a separate process
(`embedding_worker`).

Without an index the channel stays closed (`is_enabled`) and the result is the same as without
embeddings. With an index but without the package, or if the search fails, `NotApplicable` is raised
and the caller writes the reason."""

import importlib.util
import pathlib
import sqlite3
import sys

from builtalready.infra import errors, paths
from builtalready.infra.net import NotApplicable, Unavailable, read_json
from builtalready.infra.process import ProcessError, ProcessTimeout, run
from builtalready.sources.local import catalog as catalog_source

REASON_MAX = 200  # characters; the install command must fit
TIMEOUT = 60  # seconds for the search process; loading index and model takes about 3-5 s


def embeddings_path() -> pathlib.Path:
    """Directory of the index parts (`p-*.npz`) and the model (`model/`)."""
    return paths.FILES["embeddings"].path()


def parts(index: pathlib.Path) -> list[pathlib.Path]:
    """The finished parts of an index, in order (not `p-NNNN.partial.npz`, the temporary file that
    an interrupted build before 0.11 left behind)."""
    return sorted(index.glob("p-[0-9]*[0-9].npz"))


def is_enabled() -> bool:
    """Is there an embedding index on this machine (a chunk file)? If not, the channel never opens
    and the result is the same as without embeddings. With an index but without the package or the
    model, `NotApplicable` is raised (the reason is written)."""
    return bool(parts(embeddings_path()))


def missing_package() -> str | None:
    """A note if the index is on the disk but the optional packages that read it are not
    installed (every search then runs without the channel), else None."""
    packages = ("fastembed", "numpy")
    if is_enabled() and any(importlib.util.find_spec(name) is None for name in packages):
        return (
            "the semantic index is on the disk, but the package that reads it is not installed: "
            f"searches run without it; install it with: {errors.install_command('embeddings')}"
        )
    return None


def search(query: str, limit: int) -> list[int]:
    """Answer of `embedding_worker` in its own process: catalog row numbers, best first."""
    command = [
        sys.executable,
        "-P",  # a folder `builtalready` in the current directory must not run instead
        "-m",
        "builtalready",
        "embedding-search",
        f"--max={limit}",
        "--",
        query,
    ]
    try:
        return [int(row) for row in read_json(run(command, timeout=TIMEOUT), kind=list)]
    except (ProcessError, ProcessTimeout, Unavailable) as error:
        lines = str(
            getattr(error, "stderr", None) or "the embedding search did not answer"
        ).splitlines()
        raise NotApplicable(lines[-1][:REASON_MAX]) from error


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


def scan(query: str, limit: int) -> list:
    """Channel list: the first candidates of the embedding search, from their catalog rows."""
    ids = search(query, limit)
    rows = [row for row_id in ids for row in catalog_source.read_rows(None, ROW, (row_id,))]
    candidates = (catalog_source.catalog_candidate(row, rank) for rank, row in enumerate(rows, 1))
    return [candidate for candidate in candidates if candidate]
