"""Embedding channel (no network, fake encoder): the builder writes only the missing rows as chunks
and resumes where it stopped; the search puts the nearest vector first; without the package or the
index the channel drops out with a note; a non-deep run never looks at embeddings."""

import json
import sys
import tarfile
from typing import Any

import numpy as np
import pytest

from builtalready.builders import catalog_builder, embedding_builder
from builtalready.infra.net import NotApplicable, Unavailable
from builtalready.infra.process import ProcessError, ProcessTimeout, run
from builtalready.search import channels, slots
from builtalready.sources.local import catalog, embedding_worker, embeddings

ROWS = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "a/pdfcut", "split pdf pages", None, 60, "mit", "Go", "2026-01-01", 0),
    (2, "b/picture", "resize images", None, 900, "mit", "Go", "2026-01-01", 0),
    (3, "c/small", "too small", None, 10, "mit", "Go", "2026-01-01", 0),
]


def _names(candidates):
    return [a["name"] for a in candidates]


def _encode(texts):
    """A text with "pdf" becomes [1, 0], any other text [0, 1] (unit vectors)."""
    return np.array([[1.0, 0.0] if "pdf" in m else [0.0, 1.0] for m in texts], np.float32)


def _process(command, timeout):
    """Run the worker search in this process; its error comes back like a process error (stderr)."""
    assert command[1:5] == ["-P", "-m", "builtalready", "embedding-search"]
    assert timeout == embeddings.TIMEOUT
    try:
        return json.dumps(
            embedding_worker.search(command[-1], int(command[5].removeprefix("--max=")))
        )
    except NotApplicable as error:
        raise ProcessError(1, command, stderr=f"warning\n{error}\n") from error


def _no_download(*_):
    raise Unavailable("HTTP 404")


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "catalog.db"
    catalog_builder.write(path, ROWS, {}, {"sources": catalog.ATTRIBUTION})
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(path))
    monkeypatch.setenv("BUILTALREADY_EMBEDDINGS", str(tmp_path / "embeddings-en"))
    monkeypatch.setattr(embedding_worker, "encoder", lambda: _encode)
    monkeypatch.setattr(embeddings, "run", _process)
    monkeypatch.setattr(embedding_builder.release, "fetch", _no_download)
    embedding_worker.index.cache_clear()
    yield tmp_path / "embeddings-en"
    embedding_worker.index.cache_clear()


def test_builder_embeds_only_the_missing_rows_and_resumes(env):
    embedding_builder.main([])
    assert [p.name for p in env.glob("*.npz")] == ["p-0000.npz"]
    assert sorted(np.load(env / "p-0000.npz")["id"]) == [1, 2]  # 10 stars: below the threshold
    embedding_builder.main([])  # nothing missing: no new chunk
    assert len(list(env.glob("*.npz"))) == 1
    assert [a["name"] for a in embeddings.scan("pdf", 2)] == ["a/pdfcut", "b/picture"]


def test_an_empty_index_is_downloaded_and_an_old_part_is_shrunk(env, monkeypatch):
    embedding_builder.main([])
    part = env / "p-0000.npz"
    new = dict(np.load(part).items())
    assert new["vectors"].dtype == np.int8

    def fetch(_file, target):
        with tarfile.open(target, "w:gz") as tar:
            tar.add(env.parent / "p-0000.npz", "p-0000.npz")

    vectors = new["vectors"].astype(np.float16) * new["scale"][:, None].astype(np.float16)
    np.savez(env.parent / "p-0000.npz", vectors=vectors, id=new["id"], stars=new["stars"])
    part.unlink()
    monkeypatch.setattr(embedding_builder.release, "fetch", fetch)
    embedding_builder.main([])
    assert np.load(part)["vectors"].dtype == np.int8 and [f.name for f in env.iterdir()] == [
        part.name
    ]
    embedding_worker.index.cache_clear()
    assert _names(embeddings.scan("pdf", 2)) == ["a/pdfcut", "b/picture"]


def test_an_interrupted_unpacking_is_resumed_without_a_second_download(env, monkeypatch):
    embedding_builder.main([])
    good = (env / "p-0000.npz").read_bytes()
    (env.parent / "p-0000.npz").write_bytes(good)
    with tarfile.open(env / "download.tar.gz", "w:gz") as tar:
        tar.add(env.parent / "p-0000.npz", "p-0000.npz")
    (env / "p-0000.npz").unlink()

    def cut(_tar, folder, **_):
        folder.mkdir(exist_ok=True)
        (folder / "p-0000.npz").write_bytes(good[:200])
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(tarfile.TarFile, "extractall", cut)
        embedding_builder.main([])
    assert not embeddings.is_enabled()  # no torn part where the search reads
    (env / "p-0000.npz").write_bytes(good[:200])  # what an earlier version left behind
    embedding_builder.main([])
    assert [f.name for f in env.iterdir()] == ["p-0000.npz"]
    assert (env / "p-0000.npz").read_bytes() == good


def test_a_torn_temporary_file_of_an_earlier_version_is_no_part(env):
    env.mkdir()
    (env / "p-0000.partial.npz").write_bytes(b"PK cut")
    assert not embeddings.is_enabled()
    embedding_builder.main([])
    assert _names(embeddings.scan("pdf", 2)) == ["a/pdfcut", "b/picture"]


def test_without_an_index_the_channel_stays_closed_even_in_deep(env):
    with pytest.raises(NotApplicable, match="no embedding index"):
        embeddings.scan("pdf", 2)
    notes: dict[str, str] = {}
    assert "embeddings" not in channels.channels("pdf", notes, deep=True)  # no index
    embedding_builder.main([])
    assert "embeddings" not in channels.channels("pdf", notes, deep=False)  # quick: never looks
    assert _names(channels.channels("pdf", notes, deep=True)["embeddings"])[0] == "a/pdfcut"
    assert notes == {}


def test_without_the_package_the_channel_drops_with_a_note_and_the_deep_run_goes_on(
    env, monkeypatch
):
    """fastembed is optional: without it only the embedding channel drops, the others go on."""
    embedding_builder.main([])
    monkeypatch.undo()
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(env.parent / "catalog.db"))
    monkeypatch.setenv("BUILTALREADY_EMBEDDINGS", str(env))
    monkeypatch.setattr(embeddings, "run", _process)
    monkeypatch.setattr(embedding_worker, "fastembed", None)
    embedding_worker.encoder.cache_clear()
    result: dict[str, Any] = {"candidates": [], "unavailable": {}, "sources_checked": []}
    slots.add_channel_candidates(result, "pdf", "deep")
    assert "is not installed" in result["not_applicable"]["channel embeddings"]
    assert result["channel_pool"] == ["a/pdfcut"]  # the starless catalog channel goes on


def test_timeout_or_a_broken_answer_is_not_applicable(env, monkeypatch):
    def seconds(command, timeout):
        raise ProcessTimeout(command, timeout)

    for fake in (seconds, lambda *_, **__: "broken"):
        monkeypatch.setattr(embeddings, "run", fake)
        with pytest.raises(NotApplicable, match="did not answer"):
            embeddings.search("pdf", 2)


def test_a_real_process_reports_the_missing_index(monkeypatch, tmp_path):
    """No fake: the child process runs and the missing index is read from the last stderr line."""
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "catalog.db"))
    monkeypatch.setenv("BUILTALREADY_EMBEDDINGS", str(tmp_path / "embeddings-en"))
    with pytest.raises(NotApplicable, match="no embedding index on this machine"):
        embeddings.search("pdf", 2)


def test_the_quick_search_does_not_load_the_embedding_packages():
    """Importing the command loads neither numpy nor fastembed: an installed package does not slow
    the quick search."""
    code = (
        "import sys, builtalready.cli.find; "
        "print([m for m in ('numpy', 'fastembed') if m in sys.modules])"
    )
    assert run([sys.executable, "-c", code], timeout=60).strip() == "[]"


def test_a_broken_catalog_closes_the_channel_and_does_not_stop_the_search(env, monkeypatch):
    embedding_builder.main([])
    monkeypatch.setattr(embeddings, "search", lambda *_: [1])
    catalog.catalog_path().write_bytes(b"x" * 5000)
    with pytest.raises(NotApplicable, match="broken catalog"):
        embeddings.scan("pdf", 2)
