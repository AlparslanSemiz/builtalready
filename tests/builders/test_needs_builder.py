"""The index of texts about needs: the Homebrew names it joins with (a small fake catalog)."""

import contextlib
import sqlite3

from builtalready.builders import needs_builder


def test_a_formula_that_names_two_repositories_names_none(tmp_path):
    rows = [
        ("O/One", "jq json"),
        ("o/two", "shared a tool"),
        ("o/three", "shared another"),
        ("o/four", ""),
        ("o/five", None),
    ]
    catalog = tmp_path / "catalog.db"
    with contextlib.closing(sqlite3.connect(catalog)) as connection, connection:
        connection.execute("CREATE TABLE repo(name TEXT, brew TEXT)")
        connection.executemany("INSERT INTO repo VALUES (?, ?)", rows)
    assert needs_builder.brew_names(catalog) == {"jq": "o/one"}


def test_debians_names_come_before_homebrews(tmp_path, monkeypatch):
    """Both know `fd`; Debian's record names the repository itself."""
    given = []
    (catalog := tmp_path / "catalog.db").touch()
    monkeypatch.setattr(needs_builder, "collect_from_index", lambda *_: None)
    monkeypatch.setattr(needs_builder, "collect_debian", lambda _: {"fd": "o/debian"})
    monkeypatch.setattr(needs_builder, "brew_names", lambda _: {"fd": "o/brew"})
    monkeypatch.setattr(needs_builder, "fetch_bytes", lambda *_: b"")
    monkeypatch.setattr(needs_builder, "collect_tldr", lambda _raw, maps, _: given.extend(maps))
    monkeypatch.setattr(needs_builder, "write", lambda *_: 0)
    needs_builder.build(tmp_path / "needs.db", catalog, tmp_path / "hubs.db")
    assert given == [{"fd": "o/debian"}, {"fd": "o/brew"}]
