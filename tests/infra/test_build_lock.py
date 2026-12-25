"""One build of a data file at a time."""

import subprocess
import sys

import pytest

from builtalready.builders import catalog_builder, embedding_builder, fresh_builder, hub_builder
from builtalready.infra import build_lock
from builtalready.sources.local import embedding_worker
from tests.conftest import stops

HOLD = (
    "import sys, pathlib; from builtalready.infra import build_lock\n"
    "with build_lock.only_one(pathlib.Path(sys.argv[1])): print('held', flush=True); input()"
)


def test_a_second_build_stops_with_a_message_and_a_killed_one_leaves_no_lock(tmp_path, capsys):
    output = tmp_path / "new" / "hubs.db"
    other = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(output)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    with other:
        assert other.stdout and other.stdout.readline().strip() == b"held"
        with stops(capsys, "another build of"), build_lock.only_one(output):
            pytest.fail("two builds hold the lock")
        with build_lock.only_one(output.with_name("needs.db")):
            pass  # another file is free
        other.kill()
    with build_lock.only_one(output):
        pass


@pytest.mark.parametrize("builder", [catalog_builder, fresh_builder, hub_builder])
def test_every_builder_with_a_fixed_working_file_takes_the_lock(builder, tmp_path, capsys):
    output = tmp_path / "file.db"
    with build_lock.only_one(output), stops(capsys, "another build of"):
        builder.main(["--output", str(output)])


def test_the_embedding_builder_takes_the_lock(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(embedding_worker, "encoder", lambda: None)
    monkeypatch.setenv("BUILTALREADY_EMBEDDINGS", str(tmp_path / "index"))
    with build_lock.only_one(tmp_path / "index"), stops(capsys, "another build of"):
        embedding_builder.main([])
