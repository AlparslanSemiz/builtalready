"""Local catalog: the builder writes a small fake FTS5 file and the reader finds rows in it; a
missing file is not applicable and a broken one says so; a user term cannot become an FTS5
operator; a live value comes before a stale catalog value; the builder backs off at the Hugging
Face rate limit and skips a chunk that already exists."""

import sqlite3

import pytest

from builtalready.builders import catalog_builder
from builtalready.cli import find
from builtalready.core.failures import source_of
from builtalready.core.install.brew_search import BrewRecord
from builtalready.core.result import missing_sources
from builtalready.infra.net import NotApplicable
from builtalready.llm import need_spec
from builtalready.search import neighbors, one_query, pipeline
from builtalready.sources.local import catalog, catalog_names

ROWS = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "tmux/tmux", "tmux source code", None, 40000, "isc", "C", "2026-10-18 06:54:56", False),
    (2, "a/sandbox-kit", "Process sandbox for Linux", "linux sandbox", 900, "mit", "Go", "2025", 0),
    (3, "b/linux-notes", "Notes on Linux", "linux", 90000, "", "Python", "2026-01-01", True),
    (4, "../bad", "Terminal multiplexer", None, 99999, "mit", "C", "2026-01-01", False),
]
BREW = [BrewRecord("tmux", "Terminal multiplexer", "tmux/tmux", 70000, "formula", None)]


def catalog_build(index):
    """A small fake catalog made by the builder (the test never uses the real catalog)."""
    path = index / "catalog.db"
    count = catalog_builder.write(
        path, ROWS, catalog_builder.brew_mapping(BREW), {"sources": catalog.ATTRIBUTION}
    )
    assert count == len(ROWS) and not path.with_suffix(".tmp").exists()
    return path


def names(candidates):
    return [a["name"] for a in candidates]


def test_finds_by_homebrew_text_and_topic_and_a_bad_name_is_no_candidate(tmp_path):
    path = catalog_build(tmp_path)
    # "../bad" is dropped
    assert names(catalog.search_catalog([{"multiplexer"}], None, path)) == ["tmux/tmux"]
    found = catalog.search_catalog([{"linux"}, {"sandbox"}], None, path)
    assert names(found) == ["a/sandbox-kit", "b/linux-notes"]  # bm25 beats stars
    # language filter
    assert names(catalog.search_catalog([{"linux"}], "go", path)) == ["a/sandbox-kit"]
    candidate = found[0]
    assert candidate["stars"] == "?" and candidate["catalog"]["stars"] == 900
    assert candidate["topics"] == ["linux", "sandbox"] and "Process sandbox" in candidate["text"]


@pytest.mark.parametrize(
    "term", ['x" OR "linux', "linux*", "NEAR(linux sandbox)", "name:linux", '"']
)
def test_a_user_term_never_becomes_an_fts5_operator(tmp_path, term):
    path = catalog_build(tmp_path)
    catalog.search_catalog([{term}], None, path)  # no syntax error: a quoted string
    assert catalog.fts_expression([{'x" OR "linux'}]) == '"x"" OR ""linux"'
    # a term, not the OR operator
    assert catalog.search_catalog([{'x" OR "linux'}], None, path) == []


def test_a_missing_or_broken_file_is_not_applicable_with_a_rebuild_note(tmp_path):
    with pytest.raises(NotApplicable):
        catalog.search_catalog([{"linux"}], None, tmp_path / "missing.db")
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"SQLite format 3\x00" + b"\xff" * 200)
    old = tmp_path / "old.db"
    sqlite3.connect(old).execute("CREATE TABLE repo(name TEXT)").connection.close()  # old schema
    for path in (broken, old):
        with pytest.raises(NotApplicable, match="broken catalog: rebuild it"):
            catalog.search_catalog([{"linux"}], None, path)


def test_the_connection_is_closed(tmp_path, monkeypatch):
    path, closing = catalog_build(tmp_path), []
    real = sqlite3.connect

    class Traced:
        def __init__(self, *a, **k):
            self.b = real(*a, **k)

        def execute(self, *a):
            return self.b.execute(*a)

        def close(self):
            closing.append(True)
            self.b.close()

    monkeypatch.setattr(catalog.sqlite3, "connect", Traced)
    catalog.search_catalog([{"linux"}], None, path)
    assert closing == [True]


def test_a_live_value_beats_a_stale_one_which_fills_only_empty_cells_and_deleted_repos_drop():
    live = {"name": "x/y", "stars": 5, "license": "MIT", "last_push": "2026-12-01"}
    live["catalog"] = {"stars": 3, "last_push": "2026-01-01", "license": "none", "archived": True}
    stale = {"name": "a/b", "stars": "?", "license": "?", "last_push": "?", "archived": False}
    stale["catalog"] = {"stars": 9, "last_push": "2025-01-01", "license": "MIT", "archived": True}
    deleted = {"name": "s/z", "stars": "?", "catalog": stale["catalog"]}
    candidates = {"x/y": live, "a/b": stale, "s/z": deleted}
    catalog.fill_from_catalog(candidates, ["s/z"])
    assert list(candidates) == ["x/y", "a/b"]
    assert (live["stars"], live["license"], catalog.catalog_note(live)) == (5, "MIT", [])
    assert (stale["stars"], stale["license"], stale["archived"]) == (9, "MIT", True)
    assert (
        catalog.catalog_note(stale) == ["metrics from the catalog (stale)"]
        and "catalog" not in stale
    )
    # a second call gives the same note
    assert catalog.catalog_note(stale) == ["metrics from the catalog (stale)"]


@pytest.mark.usefixtures("empty_network")
def test_the_scan_counts_the_catalog_as_a_source_and_a_missing_one_is_harmless(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog_build(tmp_path)))
    result = pipeline.scan("terminal multiplexer")
    assert "ossinsight-catalog" in result["sources_checked"]
    assert result["candidates"][0]["name"] == "tmux/tmux"
    assert catalog.ATTRIBUTION in find.table(result)  # ODC-BY attribution
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "missing.db"))
    result = pipeline.scan("terminal multiplexer")
    assert "ossinsight-catalog" in result["not_applicable"]
    assert not [k for k in missing_sources(result) if "catalog" in source_of(k)]


def test_brew_mapping():
    assert catalog_builder.brew_mapping([*BREW, BrewRecord("x", "y", None, 0, "cask", None)]) == {
        "tmux/tmux": "tmux Terminal multiplexer"
    }


def test_a_long_description_is_cut_at_the_github_limit():
    candidate = catalog.catalog_candidate(
        ("o/r", "a" * 5000, None, "b" * 5000, 1, "", "", "", 0), 1
    )
    assert candidate and len(candidate["text"]) <= 3 * 350


def test_javascript_filter_keeps_typescript_rows_and_typescript_keeps_its_own(tmp_path):
    rows = [  # same columns as `ROWS`
        (1, "a/snap-ts", "Scroll snap", "scroll", 500, "mit", "TypeScript", "2026-01-01", False),
        (2, "b/snap-js", "Scroll snap", "scroll", 400, "mit", "JavaScript", "2026-01-01", False),
    ]
    path = tmp_path / "catalog.db"
    catalog_builder.write(path, rows, {}, {})
    for query in (catalog.QUERY, catalog.STARLESS):
        assert names(catalog.search_catalog([{"snap"}], "javascript", path, query)) == [
            "a/snap-ts",
            "b/snap-js",
        ]
        assert names(catalog.search_catalog([{"snap"}], "typescript", path, query)) == ["a/snap-ts"]
    assert names(catalog.search_topic("scroll", "javascript", path)) == ["a/snap-ts", "b/snap-js"]
    assert names(catalog.search_topic("scroll", "typescript", path)) == ["a/snap-ts"]


def test_neighbor_topic_comes_from_the_catalog_by_exact_topic_and_stars_else_github(
    tmp_path, monkeypatch
):
    path = catalog_build(tmp_path)
    assert names(catalog.search_topic("linux", None, path)) == ["b/linux-notes", "a/sandbox-kit"]
    # language filter
    assert names(catalog.search_topic("sandbox", "go", path)) == ["a/sandbox-kit"]
    # a topic cannot become an FTS5 operator
    assert catalog.search_topic('linux" OR "x', None, path) == []
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(path))
    monkeypatch.setattr(
        catalog.remote_search,
        "search_neighbors",
        lambda s, k: pytest.fail("GitHub used although the catalog exists"),
    )
    assert names(neighbors.scan_topic("linux tool", "sandbox")) == ["a/sandbox-kit"]
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "missing.db"))
    monkeypatch.setattr(catalog.remote_search, "search_neighbors", lambda s, k: [{"name": "gh/x"}])
    assert names(neighbors.scan_topic("linux tool", "sandbox")) == ["gh/x"]


def test_repositories_with_a_longer_topic_do_not_hide_the_exact_one(tmp_path):
    """The phrase `linux` also finds the topic `linux-kernel`: sorted out after reading."""
    path = tmp_path / "catalog.db"
    near = [
        (n, f"o/near{n}", "x", "linux-kernel", 90_000 - n, "mit", "C", "2026-01-01", False)
        for n in range(1, 30)
    ]
    exact = (99, "o/exact", "x", "linux", 100, "mit", "C", "2026-01-01", False)
    catalog_builder.write(path, [*near, exact], {}, {})
    assert names(catalog.search_topic("linux", None, path)) == ["o/exact"]


@pytest.mark.usefixtures("empty_network")
def test_the_scan_takes_the_neighbor_topic_from_the_catalog_with_stale_measures(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog_build(tmp_path)))
    monkeypatch.setattr(one_query.catalog.ranking, "neighbor_topics", lambda *a: ["sandbox"])
    result = pipeline.scan("terminal multiplexer")
    neighbor = next(a for a in result["candidates"] if a["name"] == "a/sandbox-kit")
    assert neighbor["sources"] == ["neighbor (topic:sandbox)"] and neighbor["stars"] == 900
    assert "metrics from the catalog (stale)" in neighbor["quality_notes"]


def test_sentence_pairs_rank_by_co_occurrence_and_are_empty_without_a_catalog(
    tmp_path, monkeypatch
):
    path = catalog_build(tmp_path)
    monkeypatch.setattr(catalog, "PAIR_MIN", 1)
    pairs = catalog.sentence_pairs(["linux", "sandbox", "process", "notes"], path)
    assert pairs[0] == ("sandbox", "process")  # both rare, always together: strongest
    assert ("sandbox", "notes") not in pairs  # a pair that never occurs together is missing
    # a term cannot become an operator
    assert catalog.sentence_pairs(['x" OR "linux', "sandbox"], path) == []
    assert catalog.sentence_pairs(["linux", "sandbox"], tmp_path / "missing.db") == []


@pytest.mark.usefixtures("empty_network")
def test_a_long_sentence_searches_the_strong_pair_first(monkeypatch, tmp_path):
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(catalog_build(tmp_path)))
    wanted = []

    def github(path: str, param: dict | None = None, **_: object) -> str:
        if path == "search/repositories":
            wanted.append((param or {})["q"])
        return '{"items": []}'

    monkeypatch.setattr(one_query.remote_search, "github", github)
    monkeypatch.setattr(catalog, "sentence_pairs", lambda t: [("tls", "certificates")])
    pipeline.scan("web server that sits in front of apps and gets tls certificates")
    # variants run concurrently: their order is tested in `test_ranking`
    assert "tls certificates" in wanted
    wanted.clear()
    pipeline.scan("terminal multiplexer")  # a short query searches no strong pair
    assert "tls certificates" not in wanted


def _pair_catalog(index, together):
    """A catalog where "alpha beta" occurs together in `together` repos and apart in 20 others."""
    rows = [(i, f"o/b{i}", "alpha beta", None, 10, "mit", "Go", "2026", 0)
                for i in range(together)]  # fmt: skip
    rows += [(100 + i, f"o/t{i}", ("alpha", "beta")[i % 2], None, 10, "mit", "Go", "2026", 0)
                 for i in range(20)]  # fmt: skip
    path = index / f"k{together}.db"
    catalog_builder.write(path, rows, {}, {"sources": catalog.ATTRIBUTION})
    return path


def test_a_rare_pair_is_not_strong(tmp_path):
    """A pair in at least 10 repos is strong; one in 9 is rare (noise)."""
    assert catalog.sentence_pairs(["alpha", "beta"], _pair_catalog(tmp_path, 9)) == []
    assert catalog.sentence_pairs(["alpha", "beta"], _pair_catalog(tmp_path, 10)) == [
        ("alpha", "beta")
    ]


def test_license_other_is_noassertion_and_a_badly_formed_name_skips_the_catalog(monkeypatch):
    row = ("o/a", "x", None, None, 10, "other", "Go", "2026-01-01", False)
    assert (catalog.catalog_candidate(row, 1) or {})["catalog"]["license"] == "NOASSERTION"
    monkeypatch.setattr(
        catalog_names, "read_rows", lambda *a: pytest.fail("a badly formed name reached the query")
    )
    assert catalog_names.resolve_names(["x;y", "a/b/c", "x'y"]) == []


def test_a_name_clash_with_equal_relevance_gives_no_candidate():
    """Two repos with the same name that overlap the need equally give no candidate, unless one
    is clearly better known; the one with the single highest overlap wins."""
    groups = [{"template"}, {"generator"}]
    equal = [
        ("a/cog", "template generator", None, None, 200),
        ("b/cog", "template generator", None, None, 100),
    ]
    assert catalog_names.pick_name(equal, "cog", groups) == []
    known = [("a/cog", "template generator", None, None, 300), equal[1]]
    assert catalog_names.pick_name(known, "cog", groups) == known[:1]
    disjoint = [equal[0], ("b/cog", "gear wheel", None, None, 100)]
    assert catalog_names.pick_name(disjoint, "cog", groups) == [equal[0]]


def test_a_name_the_catalog_lacks_is_found_in_the_fresh_catalog(with_model, fresh):
    """The fresh catalog is read only when the catalog has no repository by that name."""
    found = catalog_names.resolve_names(["t/one", "two", "caddyserver/caddy", "x/none"])
    assert [a["name"] for a in found] == ["t/one", "t/two", "caddyserver/caddy"]
    assert catalog_names.resolve_names(["t/one"], path=with_model) == []  # one file asked for
    assert [a["name"] for a in need_spec.resolve_names(["t/one"], [])] == ["t/one"]
    assert need_spec.resolve_names(["t/one"], [], True) == []  # nor by its bare name ("one")


def test_with_a_spec_an_older_name_in_the_fresh_catalog_does_not_replace_the_catalog_row(
    with_model, tmp_path, monkeypatch
):
    """The fresh file also holds other names of catalog repositories (here an older name of
    caddy): with a spec a wrong `owner/name` finds the catalog's row by its bare name, as before;
    without a spec the exact name is taken from the fresh file."""
    path = tmp_path / "fresh-old-names.db"
    row = (1, "old-owner/caddy", "web server", None, 900, "mit", "Go", "2026-11-01", 0)
    catalog_builder.write(path, [row], {}, {"date": "2026-12-01"})
    monkeypatch.setenv("BUILTALREADY_FRESH_CATALOG", str(path))
    spec = need_spec.resolve_names(["old-owner/caddy"], [], True)
    assert [a["name"] for a in spec] == ["caddyserver/caddy"]
    plain = need_spec.resolve_names(["old-owner/caddy"], [])
    assert [a["name"] for a in plain] == ["old-owner/caddy"]
