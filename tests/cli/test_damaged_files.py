"""The command with a damaged data file: it says which one, goes on without it and, since the file
is an optional one, ends with exit code 0."""

from pathlib import Path

import pytest

from builtalready.builders import catalog_builder
from builtalready.sources.local import catalog
from tests.fake_web import FOUND, IN_CATALOG, NEED

ROW = (1, IN_CATALOG, NEED, None, 70, "mit", "Go", "2026-12-01", 0)
GARBAGE = b"this is not a database " * 100


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """The data directory of the command, with a sound catalog."""
    directory = tmp_path / "home"
    directory.mkdir()
    attribution = {"sources": catalog.ATTRIBUTION}
    catalog_builder.write(directory / "catalog.db", [ROW], {}, attribution)
    return directory


@pytest.mark.parametrize(
    ("file", "note"),
    [
        ("catalog.db", "broken catalog: rebuild it (builtalready build-catalog"),
        ("needs.db", "broken need texts: rebuild them (builtalready build-needs"),
        ("hubs.db", "the hub index is broken or being built"),
    ],
)
def test_a_damaged_file_is_named_and_the_search_goes_on(command, home, file, note):
    (home / file).write_bytes(GARBAGE)
    ran = command(NEED)
    assert (ran.returncode, ran.stderr) == (0, ""), ran.stdout
    assert note in ran.stdout
    assert FOUND["github-search"] in ran.stdout and "Traceback" not in ran.stdout
    assert (IN_CATALOG in ran.stdout) is (file != "catalog.db")  # a sound catalog still answers
    assert (home / file).read_bytes() == GARBAGE  # nothing was written to it
