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
