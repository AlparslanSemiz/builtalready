"""The file with the repositories of the dump: filter, write, read, download (no network)."""

import pathlib

import pytest

from builtalready.builders import repositories

ROWS = [
    (7, "o/big", "two\tparts\nhere", "a b", 50, "mit", "Go", "2026-01-02 10:00:00", True),
    (9, "o/small", "tiny", None, 12, None, None, None, None),
]


def test_rows_are_split_by_stars_and_the_same_rows_give_the_same_bytes(tmp_path):
    first, second = tmp_path / "1.tsv.gz", tmp_path / "2.tsv.gz"
    assert repositories.write(first, ROWS) == repositories.write(second, iter(ROWS)) == 2
    assert first.read_bytes() == second.read_bytes()
    assert list(repositories.rows(first, main_part=True)) == [
        (7, "o/big", "two parts here", "a b", 50, "mit", "Go", "2026-01-02", True)
    ]
    assert list(repositories.rows(first, main_part=False)) == [
        (9, "o/small", "tiny", "", 12, "", "", "", False)
    ]


class FakeDuck:
    """A Hugging Face rate limit (429) on the first call, then success; keeps the queries run."""

    def __init__(self, errors):
        self.errors, self.queries = list(errors), []

    def execute(self, query):
        self.queries.append(query)
        if self.errors:
            raise self.errors.pop(0)
        target = query.rsplit("TO '", 1)[1].split("'", 1)[0]
        pathlib.Path(target).touch()  # fake COPY output


def test_filter_backs_off_on_429_skips_existing_files_and_stops_on_other_errors(
    tmp_path, monkeypatch
):
    sleeps = []
    monkeypatch.setattr(repositories, "sleep", sleeps.append)
    monkeypatch.setattr(repositories, "FILE_COUNT", 2)
    (tmp_path / "1.parquet").touch()  # an interrupted run: the existing file is skipped
    duck = FakeDuck([RuntimeError("HTTP 429 Too Many Requests")])
    repositories.filter_rows(duck, tmp_path, RuntimeError)
    assert sleeps == [repositories.BACKOFF, repositories.WAIT] and len(duck.queries) == 2
    assert "stars >= 50 OR (stars >= 10" in duck.queries[0] and (tmp_path / "0.parquet").exists()
    (tmp_path / "0.parquet").unlink()
    with pytest.raises(RuntimeError):
        repositories.filter_rows(FakeDuck([RuntimeError("HTTP 403")]), tmp_path, RuntimeError)
