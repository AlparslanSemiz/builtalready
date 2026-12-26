"""`build-hubs --hub NAME` tells a contributor whether the new list gave anything."""

import contextlib
import sqlite3

import pytest

from builtalready.builders import hub_builder
from builtalready.sources.local import hub_index
from tests.conftest import source_row


def _index(path):
    with contextlib.closing(sqlite3.connect(path)) as connection:
        connection.executescript(hub_index.SCHEMA)
        hub = hub_index.Hub("o/good", "https://x.example", "good", "CC0")
        rows = [source_row("Backup", "restic", "https://github.com/restic/restic")]
        hub_index.write(connection, "good", hub, rows)
        connection.commit()


def test_a_named_hub_without_entries_fails(tmp_path, monkeypatch, capsys):
    index = tmp_path / "hubs.db"
    _index(index)
    monkeypatch.setattr(hub_builder, "build", lambda _: "built")
    hub_builder.main(["--hub", "good", "--output", str(index)])
    assert "good: 1 entries" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="no entries from empty"):
        hub_builder.main(["--hub", "good", "--hub", "empty", "--output", str(index)])
