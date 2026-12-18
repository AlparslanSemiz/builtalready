"""Literal word counts in the local catalog: the stem does not count ("client" is no "cliente"),
a frequent stem is scaled from a sample, quotes stay text, and a missing or broken catalog gives
no counts."""

from builtalready.builders import catalog_builder
from builtalready.sources import catalog, word_counts

ROWS = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "a/mail", "mail client for the terminal", "client", 10, "mit", "Go", "2026", 0),
    (2, "b/correo", "cliente de correo", None, 10, "mit", "Go", "2026", 0),
    (3, "c/http", "HTTP clients for Go", "http", 10, "mit", "Go", "2026", 0),
    (4, "d/quote", 'say "hello"', None, 10, "mit", "Go", "2026", 0),
    (5, "e/chat", "chat on socket.io and node_js", None, 10, "mit", "Go", "2026", 0),
    (6, "f/io", "a socket for io", None, 10, "mit", "Go", "2026", 0),
]


def build(tmp_path, monkeypatch, rows=ROWS):
    path = tmp_path / "catalog.db"
    catalog_builder.write(path, rows, {}, {"sources": catalog.ATTRIBUTION})
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(path))
    return path


def test_only_rows_that_hold_the_word_itself_count(tmp_path, monkeypatch):
    build(tmp_path, monkeypatch)
    counts = word_counts.literal_counts(["client", "cliente", "clients", 'he"llo', "zzz"])
    assert counts == {"client": 1, "cliente": 1, "clients": 1, 'he"llo': 0, "zzz": 0}


def test_a_word_of_several_tokens_counts_where_they_stand_together(tmp_path, monkeypatch):
    build(tmp_path, monkeypatch)
    assert word_counts.literal_counts(["socket.io", "node_js"]) == {"socket.io": 1, "node_js": 1}


def test_a_frequent_stem_is_scaled_from_the_sample(tmp_path, monkeypatch):
    rows = [
        (i, f"o/r{i}", "client" if i % 2 else "clients", None, 1, "mit", "Go", "2026", 0)
        for i in range(1, 41)
    ]
    build(tmp_path, monkeypatch, rows)
    monkeypatch.setattr(word_counts, "SAMPLE", 10)
    assert word_counts.literal_counts(["client"]) == {"client": 20}


def test_a_missing_or_broken_catalog_gives_no_counts(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "none.db"))
    assert word_counts.literal_counts(["linux"]) == {}
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database" * 100)
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(broken))
    assert word_counts.literal_counts(["linux"]) == {}
