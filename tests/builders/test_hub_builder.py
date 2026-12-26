"""Hub index builder: it builds in a copy file and puts it in place when done (the product keeps
reading the old index; an interrupt, an unexpected error or a full disk leaves the index in use
intact and a half run resumes), the disk limit and the size limit."""

import argparse
import contextlib
import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from builtalready.builders import hub_builder, hub_indexing
from builtalready.core.texts.hub_text import Row
from builtalready.sources.local import hub_index
from tests.conftest import source_row as _s

SEP = hub_indexing.SECTION_SEPARATOR


def _hubs(*names):
    return [{"name": name, "form": "x", "license": ""} for name in names]


def _arg(tmp_path):
    output, catalog = tmp_path / "index.db", tmp_path / "no-catalog.db"
    return argparse.Namespace(
        hub=None, requests=0, stack_exchange=0, refresh=False, output=output, catalog=catalog
    )


def _fake(monkeypatch, hubs, before_write=lambda *_: None):
    """Fake hubs: each writes one part (and skips it if written: incremental).

    `before_write(db, hub)` is called before writing."""

    def collect(b, hub, *_):
        if b.execute("SELECT 1 FROM done WHERE part = ?", (hub["name"],)).fetchone():
            return []
        before_write(b, hub)
        row = _s("Backup", hub["name"], f"https://github.com/o/{hub['name']}", "backup")
        hub_index.write(
            b, hub["name"], hub_index.Hub(hub["name"], "https://h", hub["name"], ""), [row]
        )
        b.commit()
        return []

    monkeypatch.setattr(hub_builder, "hubs", lambda *_: hubs)
    monkeypatch.setattr(hub_builder, "collect", collect)


def _summary(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _installed(monkeypatch, tmp_path):
    arg = _arg(tmp_path)
    _fake(monkeypatch, _hubs("h0", "h1", "h2"))
    hub_builder.build(arg)
    return arg, _summary(arg.output)


def test_it_builds_in_a_copy_and_the_product_keeps_reading_the_old_index(monkeypatch, tmp_path):
    arg, _ = _installed(monkeypatch, tmp_path)
    seen = []

    def search(*_):  # while the build runs, the product's query reads the old (complete) index
        seen.append([a["name"] for a in hub_index.candidate_list("backup", path=arg.output)])

    _fake(monkeypatch, _hubs("h0", "h1", "h2", "h3"), search)
    hub_builder.build(arg)
    assert seen == [["o/h0", "o/h1", "o/h2"]]
    assert len(hub_index.candidate_list("backup", path=arg.output)) == 4
    assert not hub_builder.copy_path(arg.output).exists()


@pytest.mark.parametrize(
    "error", [sqlite3.OperationalError("database or disk is full"), KeyboardInterrupt()]
)
def test_an_interrupt_leaves_the_index_in_use_intact_and_the_half_run_resumes(
    monkeypatch, tmp_path, error
):
    arg, before = _installed(monkeypatch, tmp_path)

    def search(_b, hub):
        if hub["name"] == "h4":
            raise error

    _fake(monkeypatch, _hubs("h0", "h1", "h2", "h3", "h4"), search)
    with pytest.raises(type(error)):
        hub_builder.build(arg)
    assert _summary(arg.output) == before and hub_builder.copy_path(arg.output).exists()
    downloaded = []
    _fake(
        monkeypatch, _hubs("h0", "h1", "h2", "h3", "h4"), lambda _b, h: downloaded.append(h["name"])
    )
    hub_builder.build(arg)  # it resumes: h3 is not downloaded again
    assert downloaded == ["h4"] and len(hub_index.candidate_list("backup", path=arg.output)) == 5


def test_it_stops_before_starting_if_the_disk_is_too_small(monkeypatch, tmp_path, capsys):
    arg, before = _installed(monkeypatch, tmp_path)
    monkeypatch.setattr(
        hub_builder.shutil, "disk_usage", lambda _: SimpleNamespace(free=hub_builder.COPY_SHARE)
    )
    with pytest.raises(SystemExit, match="2"):
        hub_builder.build(arg)
    assert "MB free on disk, the build needs" in capsys.readouterr().err
    assert _summary(arg.output) == before and not hub_builder.copy_path(arg.output).exists()


def test_the_size_limit_applies_to_the_final_file(monkeypatch, tmp_path):
    arg, before = _installed(monkeypatch, tmp_path)
    _fake(monkeypatch, _hubs("h0", "h1", "h2", "h3"))
    monkeypatch.setattr(hub_builder, "SIZE_MAX", arg.output.stat().st_size - 1)
    assert "not put in place" in hub_builder.build(arg)
    assert _summary(arg.output) == before


def test_the_size_estimate_allows_for_the_indexing(monkeypatch, tmp_path):
    with contextlib.closing(hub_builder.open_copy(tmp_path / "d.db")) as b:
        full = b.execute("PRAGMA page_count").fetchone()[0] * 4096
        monkeypatch.setattr(hub_builder, "SIZE_MAX", int(full * (hub_builder.GUESS - 0.1)))
        with pytest.raises(hub_builder.hub_fetch.Stopped):
            hub_builder.check_size(b)


def test_the_pages_that_a_refresh_freed_do_not_count_for_the_size(monkeypatch, tmp_path):
    with contextlib.closing(hub_builder.open_copy(tmp_path / "d.db")) as b:
        used = b.execute("PRAGMA page_count").fetchone()[0] * 4096
        monkeypatch.setattr(hub_builder, "SIZE_MAX", int(used * (hub_builder.GUESS + 1)))
        hub = hub_index.Hub("h", "https://h", "h", "")
        rows = [_s("Backup", f"t{i}", f"https://github.com/o/t{i}", "x" * 500) for i in range(2000)]
        hub_index.write(b, "part", hub, rows)
        with pytest.raises(hub_builder.hub_fetch.Stopped):
            hub_builder.check_size(b)
        hub_index.write(b, "part", hub, rows[:1])  # the refresh found one row: the rest is free
        b.commit()
        hub_builder.check_size(b)


def test_a_partial_copy_leaves_no_file_and_a_reset_drops_the_index_tables(monkeypatch, tmp_path):
    arg, before = _installed(monkeypatch, tmp_path)

    def partial(source, target):
        target.write_bytes(source.read_bytes()[:4096])
        raise KeyboardInterrupt

    monkeypatch.setattr(hub_builder.shutil, "copyfile", partial)
    with pytest.raises(KeyboardInterrupt):
        hub_builder.build(arg)
    assert list(tmp_path.glob("index.db.*")) == [] and _summary(arg.output) == before
    with contextlib.closing(
        hub_builder.open_copy(arg.output)
    ) as b:  # the size estimate sees only rows
        tables = {t for (t,) in b.execute("SELECT name FROM sqlite_master")}
    assert not {"search", "tool", "tool_rank", "hub_cluster"} & tables


def _parts(monkeypatch, chunks):
    """Fake part list: hub record to part keys (one row per part); `None` means no list came."""

    def list_all(hub, _budget):
        keys = chunks[hub["name"]]
        if keys is None:
            raise hub_builder.hub_fetch.Stopped("429")
        return [
            hub_builder.hub_fetch.Part(
                a, a, "https://h", lambda a=a: [_s("B", a, f"https://{a}.example")]
            )
            for a in keys
        ]

    monkeypatch.setattr(hub_builder.hub_fetch, "chunks", list_all)
    record = {"hub": [hub | {"status": "indexed"} for hub in _hubs(*chunks)]}
    monkeypatch.setattr(hub_builder, "read_toml", lambda _file: record)


def _parts_of(path):
    with contextlib.closing(sqlite3.connect(path)) as b:
        return sorted(
            p for (p,) in b.execute("SELECT part FROM section UNION SELECT part FROM done")
        )


def test_rows_of_parts_dropped_from_the_selection_or_of_a_hub_not_in_the_registry_are_deleted(
    monkeypatch, tmp_path
):
    arg = _arg(tmp_path)
    _parts(monkeypatch, {"choice": ["l1", "l2", "l3"], "family": ["a1"], "old": ["e1"]})
    hub_builder.build(arg)
    _parts(monkeypatch, {"choice": ["l1", "l3", "l4"], "family": None})  # "old" left the registry
    notes = hub_builder.build(arg)
    assert _parts_of(arg.output) == [
        "a1",
        "l1",
        "l3",
        "l4",
    ]  # the family could not be listed: untouched
    assert "choice: stale parts deleted: 1" in notes
    assert "hub not in the registry: stale parts deleted: 1" in notes
    assert "4 hub" in notes


def test_a_build_of_one_hub_keeps_the_rows_of_the_others(monkeypatch, tmp_path):
    arg = _arg(tmp_path)
    _parts(monkeypatch, {"one": ["l1"], "two": ["t1"]})
    hub_builder.build(arg)
    arg.hub = ["one"]
    assert "deleted" not in hub_builder.build(arg)
    assert _parts_of(arg.output) == ["l1", "t1"]


@pytest.mark.parametrize("choice", [[], ["l1"]])
def test_an_empty_or_much_smaller_selection_does_not_delete_the_old_parts(
    monkeypatch, tmp_path, choice
):
    """An empty or cut answer (`200 []`, a renamed field) empties the selection. The whole hub must
    not be deleted and reach the product by the atomic swap: the parts stay and a note is added."""
    arg = _arg(tmp_path)
    _parts(monkeypatch, {"choice": ["l1", "l2", "l3"]})
    hub_builder.build(arg)
    _parts(monkeypatch, {"choice": choice})
    notes = hub_builder.build(arg)
    assert _parts_of(arg.output) == ["l1", "l2", "l3"]
    assert "choice: the selection is empty or shrank too much; old parts were not deleted" in notes


def test_a_personal_star_dump_does_not_count_as_an_independent_list(tmp_path):
    """General rule (no names): a hub whose repository name has stars/starred, or most of whose rows
    are under a root heading like "Awesome Stars" (the dump of a `starred` tool), does not count in
    "listed in N". A hub with a single question that has "Starred" counts."""
    restic = "https://github.com/restic/restic"
    hubs = {
        "u/awesome-starred": [_s("Backup", "r", restic, "backup")],
        "v/awesome": [
            _s(f"Awesome Stars ![A](https://a){SEP}Go", "r", restic, "backup"),
            _s(f"Awesome Stars ![A](https://a){SEP}C", "k", "https://github.com/k/k", ""),
        ],
        "w/awesome-backup": [_s(f"Awesome Backup{SEP}Tools", "r", restic, "backup")],
        "question": [
            _s("Need backup", "r", restic, "backup"),
            _s("Backup", "b", "https://b.x", ""),
            _s("Starred items manager", "s", "https://s.x", ""),
            *(
                Row(f"Starred q{i}", f"https://q.x/{i}", "q", f"https://q.x/{i}", "")
                for i in range(3)
            ),
        ],  # a question row is no tool: it does not count in the rule
    }
    path = tmp_path / "d.db"
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        for hub, rows in hubs.items():
            hub_index.write(b, hub, hub_index.Hub(hub, "https://h", "k", ""), rows)
        hub_indexing.index_hubs(b, tmp_path / "no-catalog.db")
    assert hub_index.candidate_list("backup", path=path)[0]["listed_in"] == 2
