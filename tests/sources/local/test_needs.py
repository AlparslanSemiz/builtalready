"""Need texts: the builder takes awesome parts from the hub index and tldr and Debian from a fake
network and writes a small file (an archive path cannot escape); the search gives the RRF of the
catalog and separate lists; without the file only the catalog runs, with a note."""

import bz2
import contextlib
import io
import json
import lzma
import sqlite3
import zipfile

import pytest

from builtalready.builders import (
    catalog_builder,
    hub_builder,
    hub_indexing,
    needs_archive,
    needs_builder,
)
from builtalready.cli import find
from builtalready.core.texts.hub_text import Row
from builtalready.infra.net import NotApplicable, Unavailable
from builtalready.search import one_query, pipeline
from builtalready.sources.local import hub_index, needs
from tests.fake_web import NOTHING

CATALOG = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "junegunn/fzf", "A command-line tool", None, 70000, "mit", "Go", "2026-10-01", False),
    (2, "a/finder-kit", "Fuzzy finder widgets", None, 60, "mit", "Python", "2026-01-01", False),
    (3, "tmux/tmux", "tmux source code", None, 40000, "isc", "C", "2026-10-18", False),
    (4, "b/notes", "Notes", None, 50, "", "Go", "2025-01-01", False),
]
RAW = [  # (lower-case repo, source, part); a repo outside the catalog is not written
    ("junegunn/fzf", "awesome", "fuzzy finder for the terminal"),
    ("junegunn/fzf", "tldr", "Command-line fuzzy finder."),
    ("tmux/tmux", "debian", "terminal multiplexer for many windows"),
    ("b/notes", "awesome", "fuzzy notes"),
    ("b/notes", "debian", "terminal notes"),
    ("other/not-in-catalog", "awesome", "fuzzy finder"),
]


@pytest.fixture
def files(tmp_path):
    """A small fake catalog and a need file made by the builder's `write`: (need, catalog)."""
    catalog = tmp_path / "catalog.db"
    catalog_builder.write(catalog, CATALOG, {}, {})
    partial = tmp_path / "needs.partial"
    with contextlib.closing(sqlite3.connect(partial)) as y:
        y.executescript(needs_builder.RAW)
        y.executemany("INSERT INTO raw VALUES (?, ?, ?)", RAW)
        y.commit()
    need = tmp_path / "needs.db"
    # the repo outside the catalog dropped
    assert needs_builder.write(need, partial, catalog, {"attribution": needs.ATTRIBUTION}) == 5
    return need, catalog


def test_recipe_lists_merge_with_the_catalog_and_the_candidate_carries_source_and_text(files):
    candidates = needs.search_needs([{"fuzzy"}, {"finder"}], None, *files)
    names = [a["name"] for a in candidates]
    # fzf has "fuzzy finder" only in the recipe
    assert names[:2] == ["junegunn/fzf", "a/finder-kit"]
    assert (
        candidates[0]["recipes"] == ["awesome", "tldr"] and "fuzzy finder" in candidates[0]["text"]
    )
    assert "recipes" not in candidates[1] and candidates[1]["catalog"]["stars"] == 60
    assert candidates[0]["rrf"] > candidates[1]["rrf"]
    assert needs.recipe_note(candidates[0]) == ["need texts: awesome, tldr"]
    assert [a["name"] for a in needs.search_needs([{"fuzzy"}], "python", *files)] == [
        "a/finder-kit"
    ]


def test_a_tool_carries_only_the_texts_of_the_lists_that_found_it(files):
    """They count for its relevance, and `recipes` names their lists."""
    tools = {tool["name"]: tool for tool in needs.search_needs([{"terminal"}], None, *files)}
    fzf = tools["junegunn/fzf"]  # its tldr text does not say "terminal"
    assert fzf["recipes"] == ["awesome"]
    assert "for the terminal" in fzf["text"] and "Command-line fuzzy" not in fzf["text"]


def test_javascript_filter_keeps_typescript_in_the_need_texts(tmp_path):
    """Only the need text says "snap", so the recipe query's filter decides."""
    catalog = tmp_path / "catalog.db"
    rows = [  # same columns as `CATALOG`
        (1, "a/kit-ts", "Widgets", None, 500, "mit", "TypeScript", "2026-01-01", False),
        (2, "b/kit-js", "Widgets", None, 400, "mit", "JavaScript", "2026-01-01", False),
    ]
    catalog_builder.write(catalog, rows, {}, {})
    partial = tmp_path / "needs.partial"
    with contextlib.closing(sqlite3.connect(partial)) as y:
        y.executescript(needs_builder.RAW)
        y.executemany(
            "INSERT INTO raw VALUES (?, ?, ?)",
            [("a/kit-ts", "awesome", "scroll snap"), ("b/kit-js", "awesome", "scroll snap")],
        )
        y.commit()
    need = tmp_path / "needs.db"
    needs_builder.write(need, partial, catalog, {"attribution": needs.ATTRIBUTION})
    found = needs.search_needs([{"snap"}], "javascript", need, catalog)
    assert sorted(a["name"] for a in found) == ["a/kit-ts", "b/kit-js"]
    found = needs.search_needs([{"snap"}], "typescript", need, catalog)
    assert [a["name"] for a in found] == ["a/kit-ts"]


def test_source_lists_are_weighted_by_stars(files):
    """In the Debian list the short "terminal notes" (50 stars) leads by bm25; log stars bring tmux
    ahead."""
    names = [a["name"] for a in needs.search_needs([{"terminal"}], None, *files)]
    assert names.index("tmux/tmux") < names.index("b/notes")


@pytest.mark.parametrize("term", ['x" OR "fuzzy', "NEAR(fuzzy finder)", "text:fuzzy"])
def test_a_user_term_never_becomes_an_fts5_operator(files, term):
    assert needs.search_needs([{term}], None, *files) == []


def test_without_the_file_only_the_catalog_runs_with_a_note_and_without_it_not_applicable(
    files, monkeypatch
):
    need, catalog = files
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog))
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need.with_name("missing.db")))
    notes: dict[str, str] = {}
    candidates = needs.scan_catalog("fuzzy finder", notes)
    assert [a["name"] for a in candidates] == [
        "a/finder-kit"
    ] and "is not on this machine" in notes[needs.NOTE_KEY]
    need.with_name("broken.db").write_bytes(b"not sqlite")
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need.with_name("broken.db")))
    assert needs.scan_catalog("fuzzy finder", notes) and "broken" in notes[needs.NOTE_KEY]
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need))
    assert needs.scan_catalog("fuzzy finder", {})[0]["name"] == "junegunn/fzf"
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog.with_name("missing.db")))
    notes = {}
    # without the catalog the source is not applicable; no extra note
    with pytest.raises(NotApplicable):
        needs.scan_catalog("fuzzy finder", notes)
    assert not notes


SOURCES = "Package: fzf\nBinary: fzf\nHomepage: https://github.com/junegunn/fzf\n"
TRANSLATION = "Package: fzf\nDescription-en: general-purpose fuzzy finder\n"


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("pages.en/common/fzf.md", "# fzf\n\n> Interactive filter program.\n")
        z.writestr("pages.en/../fzf.md", "> bad path\n")  # path escape
        z.writestr("pages/common/fzf.md", "> another language\n")
        too_long = "> " + "x" * needs_archive.TLDR_PAGE_MAX
        z.writestr("pages.en/linux/fzf.md", too_long)
    return buffer.getvalue()


class FakeNetwork:
    """Debian and tldr answers (a fake network)."""

    def payload(self, url: str, headers: dict, size_max: int) -> bytes:
        assert headers["User-Agent"] == needs_builder.HEADERS["User-Agent"]
        assert size_max == needs_builder.ARCHIVE_MAX
        if url == needs_builder.SOURCE:
            return lzma.compress(SOURCES.encode())
        return bz2.compress(TRANSLATION.encode()) if url == needs_builder.TRANSLATION else _zip()


def _index(path):
    """b/notes in two hubs (the same part once), a non-GitHub entry, a repo outside the catalog."""
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        for hub in ("x/awesome-a", "y/awesome-b"):
            rows = [
                Row(
                    f"Apps \u203a {hub}",  # the section path separator
                    "https://h#a",
                    "notes",
                    "https://github.com/b/notes",
                    "Plain notes",
                ),
                Row("Apps", "https://h#a", "site", "https://site.example", "a site"),
                Row("Apps", "https://h#a", "none", "https://github.com/gone/gone", "x"),
            ]
            hub_index.write(b, hub, hub_index.Hub(hub, "https://h", "k", ""), rows)
        hub_indexing.index_hubs(b, path.with_name("no-catalog.db"))
    return path


def _build(monkeypatch, catalog, output) -> str:
    monkeypatch.setattr(needs_builder, "fetch_bytes", FakeNetwork().payload)
    return needs_builder.build(output, catalog, _index(catalog.with_name("hubs.db")))


def _text(output) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(output)) as s:
        return s.execute("SELECT name, source, text FROM text ORDER BY name, source").fetchall()


def test_builder_takes_awesome_from_the_hub_index_and_tldr_and_debian_from_the_network(
    files, monkeypatch, capsys
):
    _, catalog = files
    output = catalog.with_name("new.db")
    assert "3 (repository, source)" in _build(monkeypatch, catalog, output)
    assert not list(catalog.parent.glob(".*"))  # no temporary file is left
    rows = _text(output)  # no bad-path or oversized tldr page, no repo outside the catalog
    assert [s[:2] for s in rows] == [
        ("b/notes", "awesome"),
        ("junegunn/fzf", "debian"),
        ("junegunn/fzf", "tldr"),
    ]
    assert rows[0][2].splitlines() == ["Apps", "Plain notes", "notes", "x/awesome-a",
                                           "y/awesome-b"]  # fmt: skip
    assert rows[1][2] == "general-purpose fuzzy finder"
    assert rows[2][2] == "Interactive filter program."
    with pytest.raises(SystemExit, match="2"):
        needs_builder.build(output, catalog, catalog.with_name("no-hubs.db"))
    assert "build-hubs" in capsys.readouterr().err


def test_the_archive_limit_and_a_truncated_archive_are_unavailable(monkeypatch):
    monkeypatch.setattr(needs_archive, "OPEN_MAX", 10)
    with pytest.raises(Unavailable, match="size limit"):
        needs_archive.unpack(lzma.compress(b"x" * 100), lzma.LZMADecompressor())
    with pytest.raises(Unavailable):
        needs_archive.unpack(bz2.compress(b"abc")[:-4], bz2.BZ2Decompressor())
    with pytest.raises(Unavailable, match="tldr"):
        list(needs_archive.tldr_pages(b"not a zip"))


def test_the_catalog_source_merges_need_texts_with_attribution_and_a_note(files, monkeypatch):
    """The link to `pipeline.scan`: the catalog source merges with the recipes, and the table shows
    the recipe note and the attribution. Without the need file the catalog is still searched and
    the note does not spoil the measurement."""
    need, catalog = files
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog))
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need))
    monkeypatch.setattr(one_query.remote_search, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *a, **k: json.dumps(NOTHING))
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))
    result = pipeline.scan("fuzzy finder")
    fzf = next(a for a in result["candidates"] if a["name"] == "junegunn/fzf")
    assert "need texts: awesome, tldr" in fzf["quality_notes"]
    assert needs.ATTRIBUTION in find.table(result)
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need.with_name("missing.db")))
    result = pipeline.scan("fuzzy finder")
    assert (
        "ossinsight-catalog" in result["sources_checked"]
        and needs.NOTE_KEY in result["unavailable"]
    )
    assert needs.ATTRIBUTION not in find.table(result)


@pytest.mark.parametrize("damage", ["interrupted", "schema", "kind"])
def test_a_broken_interrupted_or_wrong_schema_file_does_not_drop_the_search(
    files, monkeypatch, damage
):
    """A broken need file: the catalog alone and a note (not applicable); the need does not become
    unmeasurable."""
    need, catalog = files
    if damage == "interrupted":
        need.write_bytes(need.read_bytes()[:3000])
    else:
        with contextlib.closing(sqlite3.connect(need)) as s:
            if damage == "schema":
                s.execute("DROP TABLE recipe")
            else:  # name is a number, id is text: a row of the wrong type drops, no crash
                s.execute("UPDATE text SET name = 7, catalog_id = 'x' WHERE source = 'awesome'")
            s.commit()
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog))
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need))
    notes: dict[str, str] = {}
    candidates = needs.scan_catalog("fuzzy finder", notes)
    assert candidates and "a/finder-kit" in [a["name"] for a in candidates]
    assert (needs.NOTE_KEY in notes) == (damage != "kind")


def test_a_symlink_as_output_does_not_overwrite_its_target_and_leaves_no_temporary_file(
    files, monkeypatch
):
    _, catalog = files
    output = catalog.with_name("new.db")
    target = catalog.with_name("other.txt")
    target.write_text("do not touch")
    output.symlink_to(target)
    _build(monkeypatch, catalog, output)
    assert target.read_text() == "do not touch" and not output.is_symlink() and _text(output)
    assert not list(catalog.parent.glob(".*"))  # the temporary files are hidden ones


def test_an_error_message_does_not_leak_text_of_the_file():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("pages.en/common/HIDDEN-CONTENT.md", "x" * 100)
    with pytest.raises(Unavailable) as error:
        # the name in the local header does not match the central directory: zipfile names both
        list(needs_archive.tldr_pages(buffer.getvalue().replace(b"CONTENT.md", b"CONTENX.md", 1)))
    assert "HIDDEN" not in str(error.value)
    with pytest.raises(Unavailable) as error:
        needs_archive.unpack(b"HIDDEN-CONTENT" * 10, lzma.LZMADecompressor())
    assert "HIDDEN" not in str(error.value)


def test_with_the_model_the_sub_queries_also_use_need_texts_without_recursion(files, monkeypatch):
    """Model on: a sub-query goes through the catalog source (with the need texts) and does not go
    back to the model; the candidate is one row. The scan also goes on without the need texts and
    with `--no-model` (`model=False`)."""
    need, catalog = files
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog))
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need))
    monkeypatch.setattr(one_query.remote_search, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *a, **k: json.dumps(NOTHING))
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))
    sentence = "I want an interactive tool to pick files from a long list with fuzzy matching"
    asked: list[str] = []

    def suggestion(query: str, ask: object = None) -> pipeline.expansion.Answer:
        asked.append(query)
        assert asked.count(query) == 1, "recursion: the sub-query went to the model again"
        return pipeline.expansion.Answer(
            {"queries": ["fuzzy finder"], "names": ["fzf"]}, "", "codex", []
        )

    monkeypatch.setattr(pipeline.expansion, "suggest", suggestion)
    result = pipeline.scan(sentence)
    names = [a["name"] for a in result["candidates"]]
    assert asked == [sentence] and names.count("junegunn/fzf") == 1 and "model" in result["model"]
    assert "model" in result["sources_checked"]
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need.with_name("missing.db")))
    asked.clear()
    # no need file: the note of the sub-query reaches the top result too
    result = pipeline.scan(sentence)
    assert needs.NOTE_KEY in result["unavailable"] and "junegunn/fzf" in [
        a["name"] for a in result["candidates"]
    ]
    result = pipeline.scan(sentence, model=False)
    assert "off" in result["model"] and "ossinsight-catalog" in result["sources_checked"]


def test_the_xz_memory_limit_is_given_in_the_builder(monkeypatch):
    monkeypatch.setattr(needs_builder, "fetch_bytes", FakeNetwork().payload)
    monkeypatch.setattr(needs_archive, "XZ_MEMORY", 1 << 20)
    with contextlib.closing(sqlite3.connect(":memory:")) as y:
        y.executescript(needs_builder.RAW)
        with pytest.raises(Unavailable, match="could not be opened"):
            needs_builder.collect_debian(y)


def test_a_limited_merge_of_the_parts_gives_the_first_6000_characters_of_the_ordered_merge(
    files, monkeypatch
):
    """60 parts of 2000 characters: merging first and cutting later hits the SQLite length limit
    (50 thousand here); the limited merge gives exactly the first 6000 characters of the ordered
    merge."""
    _, catalog = files
    partial, output = catalog.with_name("p.partial"), catalog.with_name("p.db")
    chunks = [f"{i:02d}" + "x" * 1998 for i in range(60)]
    with contextlib.closing(sqlite3.connect(partial)) as y:
        y.executescript(needs_builder.RAW)
        opposite = [(p,) for p in reversed(chunks)]  # part order, not insertion order
        y.executemany("INSERT INTO raw VALUES ('b/notes', 'awesome', ?)", opposite)
        y.commit()
    original = sqlite3.connect

    def limited(*a, **k):
        connection = original(*a, **k)
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 50_000)
        return connection

    monkeypatch.setattr(needs_builder.sqlite3, "connect", limited)
    needs_builder.write(output, partial, catalog, {})
    monkeypatch.setattr(needs_builder.sqlite3, "connect", original)
    assert _text(output) == [("b/notes", "awesome", "\n".join(sorted(chunks))[:6000])]


def test_no_temporary_file_is_left_after_a_write_error(files):
    _, catalog = files
    empty = catalog.with_name("empty.partial")
    sqlite3.connect(empty).close()  # no `raw` table: the merge fails
    with pytest.raises(sqlite3.OperationalError):
        needs_builder.write(catalog.with_name("h.db"), empty, catalog, {})
    assert not list(catalog.parent.glob(".*")) and not catalog.with_name("h.db").exists()


def test_the_candidate_list_is_cut_at_catalog_max(files, monkeypatch):
    monkeypatch.setattr(needs, "CATALOG_MAX", 1)
    assert len(needs.search_needs([{"fuzzy"}], None, *files)) == 1


def test_a_broken_need_file_does_not_leak_its_text_into_the_note(files, monkeypatch):
    need, catalog = files
    with contextlib.closing(sqlite3.connect(need)) as s:
        s.executescript('DROP TABLE text; CREATE VIEW text AS SELECT * FROM "HIDDEN-TABLE";')
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog))
    monkeypatch.setenv("BUILTALREADY_NEEDS", str(need))
    notes: dict[str, str] = {}
    assert needs.scan_catalog("fuzzy finder", notes)
    assert "broken" in notes[needs.NOTE_KEY] and "HIDDEN" not in notes[needs.NOTE_KEY]


def test_need_texts_are_not_derived_from_a_partial_hub_index(files, monkeypatch, capsys):
    """From a hub index that is not indexed (its build is not finished, e.g. a copy being built)
    no need texts are derived: the build stops with a clear message and leaves no progress file."""
    _, catalog = files
    partial = catalog.with_name("partial.db")
    with contextlib.closing(hub_builder.open_copy(partial)) as b:
        hub_index.write(b, "h", hub_index.Hub("h", "https://h", "k", ""), [])
        b.commit()
    monkeypatch.setattr(needs_builder, "fetch_bytes", FakeNetwork().payload)
    before = set(catalog.parent.iterdir())
    with pytest.raises(SystemExit, match="2"):
        needs_builder.build(catalog.with_name("new.db"), catalog, partial)
    assert "incomplete" in capsys.readouterr().err
    assert set(catalog.parent.iterdir()) == before
