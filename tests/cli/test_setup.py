"""Command routing, file locations, the setup plan and the status report."""

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from builtalready import __main__
from builtalready.__main__ import route
from builtalready.builders import catalog_builder, hub_builder, needs_builder
from builtalready.cli import setup
from builtalready.infra import paths
from builtalready.infra.net import Unavailable
from builtalready.sources.local import embedding_worker
from tests.conftest import stops


def test_commands_are_routed_and_anything_else_is_a_search():
    assert route(["setup", "--dry-run"]) == ("builtalready.cli.setup", "setup", ["--dry-run"])
    assert route(["exam", "e.toml", "--details"])[2] == ["--exam", "e.toml", "--details"]
    assert route(["markdown link checker", "--json"])[2] == ["markdown link checker", "--json"]
    assert route(["find", "setup"]) == ("builtalready.cli.find", "main", ["setup"])


def test_a_missing_extra_is_one_line_and_not_a_traceback(monkeypatch, capsys):
    monkeypatch.setattr(embedding_worker, "fastembed", None)
    embedding_worker.encoder.cache_clear()
    with stops(capsys, "uv tool install --force 'builtalready[embeddings"):
        __main__.main(["build-embeddings"])


def test_file_locations_single_variable_beats_home_beats_xdg(tmp_path, monkeypatch):
    catalog = paths.FILES["catalog"]
    for name in ("BUILTALREADY_CATALOG", "BUILTALREADY_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert catalog.path() == tmp_path / "builtalready" / "catalog.db"
    monkeypatch.setenv("BUILTALREADY_HOME", str(tmp_path / "home"))
    assert catalog.path() == tmp_path / "home" / "catalog.db"
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "elsewhere.db"))
    assert catalog.path() == tmp_path / "elsewhere.db"


def test_plan_skips_existing_files_but_always_updates_incremental_ones():
    def files(*args):
        return [s.file for s in setup.plan(*args)]

    assert files(False, False, lambda _: True) == ["fresh-catalog", "hubs"]
    assert files(True, False, lambda _: True) == ["catalog", "fresh-catalog", "hubs", "needs"]
    assert files(False, True, lambda _: False)[:2] == ["catalog", "embeddings"]
    # on request always: the folder exists from the first second of an interrupted download on
    assert files(False, True, lambda _: True) == ["embeddings", "fresh-catalog", "hubs"]


def test_setup_names_the_extra_when_a_package_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(setup.importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(setup, "plan", lambda *_: setup.STEPS)
    monkeypatch.setattr(setup, "_build", lambda step: pytest.fail(f"{step.file} was built first"))
    with stops(capsys, "builtalready[embeddings"):
        setup.setup(["--embeddings"])


def test_status_names_a_model_at_its_limit(monkeypatch):
    monkeypatch.setattr(setup.process_tree, "find", lambda name: None if name == "gh" else name)
    note = setup.limits.reason_of("codex", "usage limit reached")
    access = setup._access()
    assert access == {"codex": f"installed, {note}", "claude": "installed", "gh": "missing"}


def test_status_keeps_the_limit_when_its_check_is_due(monkeypatch):
    monkeypatch.setattr(setup.process_tree, "find", lambda name: None if name == "gh" else name)
    clock = [1_800_000_000.0]
    monkeypatch.setattr(setup.limits, "now", lambda: clock[0])
    note = setup.limits.reason_of("codex", "usage limit reached, try again in 2 days")
    clock[0] += setup.limits.RECHECK_S
    assert setup._access()["codex"] == f"installed, {note}, the next call checks again"


def test_status_says_when_the_semantic_index_has_no_package_to_read_it(
    tmp_path, monkeypatch, capsys
):
    """Seen in a measurement: the index was on the disk, the optional package was gone, and every
    search ran without the channel while nothing said so."""
    monkeypatch.setattr(setup, "_access", lambda: {"gh": "logged in"})
    monkeypatch.setenv("BUILTALREADY_HOME", str(tmp_path))
    monkeypatch.delenv("BUILTALREADY_EMBEDDINGS", raising=False)
    monkeypatch.setattr(setup.embeddings.importlib.util, "find_spec", lambda name: None)
    setup.status([])
    assert "note:" not in capsys.readouterr().out  # no index: nothing to say
    (tmp_path / "embeddings-en").mkdir()
    (tmp_path / "embeddings-en" / "p-0000.npz").write_bytes(b"x")
    setup.status([])
    assert "note: the semantic index is on the disk, but the package" in capsys.readouterr().out
    setup.status(["--json"])
    assert "builtalready[embeddings" in json.loads(capsys.readouterr().out)["notes"][0]
    monkeypatch.setattr(setup.embeddings.importlib.util, "find_spec", lambda name: object())
    setup.status(["--json"])
    assert json.loads(capsys.readouterr().out)["notes"] == []


def test_status_shows_the_age_of_the_fresh_data_and_no_index_without_a_part(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(setup, "_access", lambda: {"gh": "logged in"})
    monkeypatch.setenv("BUILTALREADY_HOME", str(tmp_path))
    monkeypatch.delenv("BUILTALREADY_FRESH_CATALOG")
    monkeypatch.delenv("BUILTALREADY_EMBEDDINGS", raising=False)
    day = datetime.now(UTC).date() - timedelta(days=35)
    metadata = {"date": "2026-12-18", "last_snapshot": f"{day} 09:08:19"}
    catalog_builder.write(tmp_path / "fresh-catalog.db", [], {}, metadata)
    (tmp_path / "embeddings-en").mkdir()  # an interrupted download
    setup.status(["--json"])
    files = {f["name"]: f for f in json.loads(capsys.readouterr().out)["files"]}
    fresh = files["fresh-catalog"]
    assert (fresh["age_days"], fresh["data_age_days"], fresh["data_date"]) == (0, 35, str(day))
    assert files["embeddings"]["exists"] is False
    setup.status([])
    assert "0.0 MB, data 35 days old " in capsys.readouterr().out


def test_status_reports_missing_and_existing_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup, "_access", lambda: {"gh": "logged in"})
    monkeypatch.setenv("BUILTALREADY_HOME", str(tmp_path))
    monkeypatch.delenv("BUILTALREADY_CATALOG")
    (tmp_path / "catalog.db").write_bytes(b"x" * 2**20)
    setup.status(["--json"])
    report = json.loads(capsys.readouterr().out)
    files = {f["name"]: f for f in report["files"]}
    assert files["catalog"]["megabytes"] == 1.0 and files["needs"]["exists"] is False
    assert report["access"] == {"gh": "logged in"}
    setup.status([])
    out = capsys.readouterr().out
    assert "builtalready setup" in out and "missing" in out
    assert "access: gh: logged in" in out


def test_status_asks_gh_through_the_adapter_that_turns_its_telemetry_off(monkeypatch):
    asked = []
    monkeypatch.setattr(setup.process_tree, "find", lambda name: name)
    monkeypatch.setattr(setup.github_cli, "gh", lambda *args, **_: asked.append(args))
    assert setup._access()["gh"] == "logged in"
    assert asked == [("auth", "status", "--hostname", "github.com")]


def test_status_measures_folders_in_folders_and_asks_gh_meanwhile(tmp_path, monkeypatch, capsys):
    (tmp_path / "cache" / "github" / "deep").mkdir(parents=True)
    for place in ("a", "github/b", "github/deep/c"):
        (tmp_path / "cache" / place).write_bytes(b"x" * 2**20)
    monkeypatch.setenv("BUILTALREADY_HOME", str(tmp_path))
    together = threading.Barrier(2, timeout=5)  # broken if one waits for the other to end
    size = setup._size

    def sized(path):
        together.wait()
        return size(path)

    def access():
        together.wait()
        return {"gh": "logged in"}

    monkeypatch.setattr(setup, "_size", sized)
    monkeypatch.setattr(setup, "_access", access)
    setup.status(["--json"])
    report = json.loads(capsys.readouterr().out)
    sizes = {file["name"]: file.get("megabytes") for file in report["files"]}
    assert sizes["cache"] == 3.0 and report["access"] == {"gh": "logged in"}


def test_a_dry_run_says_what_each_file_is_for_its_size_and_place(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BUILTALREADY_HOME", str(tmp_path))
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(tmp_path / "elsewhere" / "n.db"))
    monkeypatch.setattr(setup, "_build", lambda step: pytest.fail(f"{step.file} was built"))
    setup.setup(["--dry-run"])
    out = capsys.readouterr().out
    assert f"hubs: {paths.FILES['hubs'].description}" in out
    assert "about 345 MB, about 30 minutes" in out and str(tmp_path / "elsewhere" / "n.db") in out
    assert "embeddings" not in out  # only on request


def test_setup_runs_every_step_whose_package_is_installed(monkeypatch, capsys):
    monkeypatch.setattr(setup.importlib.util, "find_spec", str)
    builder = MagicMock()
    monkeypatch.setattr(setup.importlib, "import_module", lambda _name: builder)
    monkeypatch.setattr(setup, "plan", lambda *_: list(setup.STEPS))
    setup.setup([])
    out = capsys.readouterr().out
    assert out.count(" done (") == len(setup.STEPS), out


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (Unavailable("HTTP Error 503"), "HTTP Error 503"),
        (sqlite3.OperationalError("disk is full"), "internal error: OperationalError"),
        (SystemExit("no catalog"), "no catalog"),
        (SystemExit(2), "see above"),
    ],
    ids=["service down", "disk full", "file missing", "builder said it"],
)
def test_a_failing_step_is_named_and_the_others_still_run(monkeypatch, capsys, failure, reason):
    built = []

    def module(name):
        def main(_argv):
            if name.endswith("fresh_builder"):
                raise failure
            built.append(name.rpartition(".")[2])

        return MagicMock(main=main)

    monkeypatch.setattr(setup.importlib, "import_module", module)
    steps = [step for step in setup.STEPS if step.file != "embeddings"]
    monkeypatch.setattr(setup, "plan", lambda *_: steps)
    with pytest.raises(SystemExit) as exit_info:
        setup.setup([])
    err = capsys.readouterr().err
    assert exit_info.value.code == 2 and built == [
        "catalog_builder",
        "hub_builder",
        "needs_builder",
    ]
    assert f"fresh-catalog failed: {reason}" in err and "not built: fresh-catalog" in err


def test_a_full_disk_is_one_line_and_not_a_traceback(monkeypatch, capsys):
    def full(_argv):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(__main__.importlib, "import_module", lambda _: MagicMock(main=full))
    with stops(capsys, "database or disk is full"):
        __main__.main(["build-catalog"])


def test_an_interrupt_of_the_longest_step_ends_the_setup(monkeypatch, capsys):
    """`build-hubs` says that it can be resumed; the next step must not start all the same."""

    def interrupted(_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(hub_builder, "build", interrupted)
    monkeypatch.setattr(needs_builder, "main", lambda _: pytest.fail("the next step ran"))
    steps = [step for step in setup.STEPS if step.file in ("hubs", "needs")]
    monkeypatch.setattr(setup, "plan", lambda *_: steps)
    with pytest.raises(SystemExit) as exit_info:
        __main__.main(["setup"])
    assert exit_info.value.code == 130
    err = capsys.readouterr().err
    assert "resumes from the copy" in err and "builtalready: interrupted" in err
