"""Extra channels and the single-slot rule: the starless ranking puts a small relevant tool first;
the slots keep the first 3 rows and the top of the list, never exceed the channel quota, a
candidate from several channels takes one place and goes first, and the place of an empty channel
stays with the main list. The judge pool gets the first 5 of every channel and the tail of the
extra channels is cut above the limit. The age of the fresh catalog is in the table, with a
warning after 90 days. The fresh builder skips what the catalog has, refuses a cut or broken answer
and writes a searchable file from fake parts without a network."""

import gzip
import urllib.parse
from datetime import date
from typing import Any

import pytest

from builtalready.builders import catalog_builder, fresh_builder, repositories
from builtalready.cli import find
from builtalready.core import quality
from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.judgment import judging
from builtalready.core.need import spec_rules
from builtalready.core.view import render
from builtalready.infra.net import Unavailable
from builtalready.llm import judge
from builtalready.search import channels, one_query, pipeline, slots
from builtalready.sources.local import catalog
from tests import factories
from tests.conftest import fake_github

CATALOG = [  # id, name, description, topics, stars, license, language, push, archived
    (
        1,
        "dev/big",
        "office suite: split and merge pdf files, mail, calendar and other things",
        None,
        90000,
        "mit",
        "Go",
        "2026-01-01",
        0,
    ),
    (2, "person/pdfcut", "split pdf pages", None, 60, "mit", "Go", "2026-01-01", 0),
    *(
        (i, f"filler/d{i}", f"unrelated tool number {i}", None, 100, "mit", "Go", "2026", 0)
        for i in range(3, 12)
    ),
]


def _candidate(name, source="github-search"):
    return empty_candidate(name, f"https://github.com/{name}") | {"sources": [source]}


def _names(candidates):
    return [a["name"] for a in candidates]


def _result(n):
    return {
        "candidates": [_candidate(f"s/{i}") for i in range(n)],
        "unavailable": {},
        "sources_checked": [],
    }


def test_starless_rank_puts_the_small_relevant_tool_first(tmp_path, monkeypatch):
    path = tmp_path / "catalog.db"
    catalog_builder.write(path, CATALOG, {}, {"sources": catalog.ATTRIBUTION})
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(path))
    assert _names(catalog.search_catalog([{"split"}, {"pdf"}], None, path)) == [
        "dev/big",
        "person/pdfcut",
    ]
    call = fake_github(monkeypatch)
    result = _result(12)
    slots.add_channel_candidates(
        result, "split pdf"
    )  # measured quota: no slot for the catalog channel
    assert result == _result(12) and call == []  # no fresh catalog or hub index: same list
    monkeypatch.setitem(channels.QUOTA, "catalog", 2)
    slots.add_channel_candidates(result, "split pdf")
    assert _names(result["candidates"])[8:10] == ["person/pdfcut", "dev/big"]  # verified live
    assert _names(result["candidates"])[:8] == [f"s/{i}" for i in range(8)]
    assert result["candidates"][8]["stars"] == 10 and "catalog" not in result["candidates"][8]


def test_fresh_candidate_enters_the_slot_after_verification_404_drops_archived_gets_a_note(
    monkeypatch, fresh
):
    call = fake_github(monkeypatch, absent={fresh[0]}, archived={fresh[1]})
    result = _result(12)
    slots.add_channel_candidates(result, "split pdf")
    expected = [*_names(_result(9)["candidates"]), fresh[1], "s/9", "s/10", "s/11"]
    assert _names(result["candidates"]) == expected
    incoming = result["candidates"][9]
    assert incoming["stars"] == 10 and incoming["extra_channel"] and "catalog" not in incoming
    assert incoming["sources"].count("extra channel: fresh") == 1  # not repeated in round two
    assert "archived" in quality.quality_notes(incoming, date(2026, 12, 16))  # note in the table
    assert call == fresh[:2] and result["not_found"] == [fresh[0]]  # 404 dropped, next one came


def test_unverified_fresh_candidate_stays_out_of_the_slot_and_shows_below(monkeypatch, fresh):
    fake_github(monkeypatch, error=set(fresh))  # network or quota: none could be verified
    result = _result(12)
    slots.add_channel_candidates(result, "split pdf")
    assert result["candidates"] == _result(12)["candidates"]  # the list did not move
    assert result["unverified"] == [{"name": a, "url": ""} for a in fresh]
    table = render.table(result | {"query": "split pdf", "registry_matches": [], "model": ""}, [])
    assert f"not in the list): {', '.join(fresh)}\n" in table


@pytest.mark.usefixtures("empty_network")
def test_fresh_candidate_does_not_hide_an_incomplete_result_and_text_is_escaped(
    monkeypatch, fresh, capsys
):
    """The main list is empty and a source could not be scanned: the result is incomplete (exit
    code 3) even if the fresh candidate enters the list. The description from an outside source
    is escaped in the table (it cannot become a link, HTML or a cell)."""
    fake_github(monkeypatch)
    bad = "[tick](javascript:x) | <b>"

    def starless(_query, path):
        found = catalog.search_catalog([{"pdf"}], None, path, catalog.STARLESS) if path else []
        return [a | {"description": bad} for a in found]

    monkeypatch.setattr(channels, "_list", starless)

    def off(*_):
        raise Unavailable("hn off")

    monkeypatch.setattr(one_query.remote_search, "search_hn", off)
    with pytest.raises(SystemExit) as exit_info:
        find.main(["split pdf"])
    output = capsys.readouterr().out
    assert exit_info.value.code == find.INCOMPLETE_EXIT and output.startswith(
        "INCOMPLETE RESULT: hn unavailable"
    )
    assert fresh[0] in output and "\\[tick\\]\\(javascript:x\\) \\| \\<b\\>" in output


@pytest.mark.usefixtures("empty_network")
@pytest.mark.parametrize(
    "mode", [pipeline.expansion.ModelPlan(), pipeline.expansion.ModelPlan(deep=True)]
)
def test_without_channel_files_the_result_equals_one_without_extra_channels(monkeypatch, mode):
    """No starless catalog, fresh catalog, hub index or embeddings file (conftest): `scan` gives
    the same result as if the extra channel step did not exist (then only the deps.dev score
    runs); no extra reads."""
    call = fake_github(monkeypatch)
    monkeypatch.setattr(pipeline.web_search, "add_web_candidates", lambda *_: None)
    monkeypatch.setattr(
        one_query.remote_search,
        "search_github",
        lambda *_: ([_candidate("o/a"), _candidate("o/b")], []),
    )
    with_channels, first = pipeline.scan("split pdf", model=mode), len(call)
    monkeypatch.setattr(pipeline.slots, "add_channel_candidates", lambda *_: None)
    assert with_channels == pipeline.scan("split pdf", model=mode)
    assert call[:first] == call[first:]  # no extra live reads


def test_single_slot_rule_quota_multi_channel_candidate_and_empty_channel():
    extra_flags = {f"s/{i}" for i in range(10)}
    lists = {
        "catalog": [
            _candidate("s/1"),
            _candidate("k/0"),
            _candidate("common"),
            _candidate("k/1"),
            _candidate("k/2"),
        ],
        "fresh": [],  # empty channel: its place stays with the main list
        "dir": [_candidate("common"), _candidate("d/0"), _candidate("d/1")],
    }
    selected = channels.select(extra_flags, lists, {"catalog": 3, "fresh": 1, "dir": 2})
    assert _names(selected) == ["common", "k/0", "k/1", "d/0", "d/1"]  # common: one place, first
    assert selected[0]["sources"][-1] == "extra channel: catalog, dir"
    in_order = [_candidate(f"s/{i}") for i in range(12)]
    result = _names(channels.place(in_order, selected))
    assert result[:5] == [f"s/{i}" for i in range(5)] and result[5:10] == _names(selected)
    assert result[10:] == [f"s/{i}" for i in range(5, 12)]  # the rows that moved down are kept
    assert _names(channels.place(in_order, [])) == _names(in_order)  # no channel: same list
    assert _names(channels.place(in_order[:2], selected[:1]))[:2] == ["s/0", "s/1"]  # short list


def test_slot_carries_the_richer_row_from_further_down():
    in_order = [_candidate(f"s/{i}") for i in range(12)]
    in_order[11]["stars"] = 77
    slot = channels.select(set(), {"catalog": [_candidate("s/11", "catalog")]}, {"catalog": 1})
    result = channels.place(in_order, slot)
    assert result[9]["name"] == "s/11" and result[9]["stars"] == 77 and len(result) == 12
    assert result[9]["sources"] == ["github-search", "extra channel: catalog"]


def test_judge_pool_takes_five_per_channel_and_cuts_the_extra_channels_at_the_limit(monkeypatch):
    main_part = [_candidate(f"s/{i}") for i in range(40)]
    lists = {k: [_candidate(f"{k}/{i}") for i in range(8)] for k in ("catalog", "fresh", "dir")}
    lists["catalog"].insert(0, _candidate("s/30"))  # in the main list outside the pool: no new row
    monkeypatch.setattr(channels, "POOL_MAX", 12)
    result: dict[str, Any] = {"candidates": list(main_part)}
    channels.into_pool(result, lists)
    expected = ["s/30", *(f"catalog/{i}" for i in range(4)), *(f"fresh/{i}" for i in range(5))]
    assert result["channel_pool"] == [*expected, "dir/0", "dir/1"]  # the end of `dir` was cut
    assert (
        _names(result["candidates"][:40]) == _names(main_part)
        and len(result["candidates"]) == 40 + 11
    )
    pool = _names(judging.pool(result["candidates"], result["channel_pool"]))
    assert set(pool) == set(_names(main_part[: judging.POOL])) | set(result["channel_pool"])


def test_judge_prompt_carries_the_channel_pool(with_model, monkeypatch):
    monkeypatch.setattr(judge, "read_readmes", lambda *_: 0)
    result = {
        "query": "split pdf",
        "spec": spec_rules.merge({"job": "Split pdf."}, None),
        "candidates": [_candidate(f"s/{i}") for i in range(30)],
        "channel_pool": ["s/29"],
        "unavailable": {},
        "sources_checked": [],
        "not_applicable": {},
    }
    asked = []
    judge.evaluate(result, lambda prompt: asked.append(prompt) or {"items": []})
    everything = "".join(asked)  # the pool is split into parts
    assert '"name": "s/29"' in everything and '"name": "s/28"' not in everything


def test_fresh_note_shows_the_age_and_warns_after_90_days(tmp_path, monkeypatch):
    assert channels.fresh_note() == []  # no file: no line
    path = tmp_path / "fresh.db"
    dates = {"date": "2026-12-01", "last_snapshot": "2026-11-01 09:08:19"}
    catalog_builder.write(path, [], {}, dates)
    monkeypatch.setenv("BUILTALREADY_FRESH_CATALOG", str(path))
    line = channels.fresh_note(date(2026, 12, 16))[0]  # the age of the data, not of the build
    assert line.startswith("Fresh catalog: data of 2026-11-01 (45 days old); source: ")
    assert "renew" not in channels.fresh_note(date(2027, 2, 15))[0]  # old data in a new build
    assert "built 2026-12-01, over 90 days ago, renew" in channels.fresh_note(date(2027, 3, 2))[0]
    catalog_builder.write(path, [], {}, {"date": "2026-12-01"})
    assert "Fresh catalog: age unknown; source" in channels.fresh_note(date(2026, 12, 16))[0]


def test_fresh_rows_skip_what_the_catalog_has():
    in_catalog = "Old/Tool\texists\t\t500\t\tGo\t2026-01-01\t0\t2026-11-18 01:00:00"  # capitals
    lines = [
        "new/tool\tsplit\u2028pdf pages\tpdf\t12\tmit\tGo\t2026-11-01\t0\t2026-11-19 09:00:00",
        in_catalog,
    ]
    text = "\n".join(lines) + "\n"
    metadata = {}
    rows = list(fresh_builder.fresh_rows(text, {"old/tool"}, metadata))
    assert rows == [
        ("new/tool", "split\u2028pdf pages", "pdf", 12, "mit", "Go", "2026-11-01", False)
    ]
    assert metadata == {"last_snapshot": "2026-11-19 09:00:00"}


ROW = b"new/pdfcut\tsplit pdf pages\tpdf\t12\tmit\tGo\t2026-11-01\t1\t2026-11-19 09:00:00\n"
SERVER_ERROR = b"Code: 159. DB::Exception: Timeout exceeded. (TIMEOUT_EXCEEDED)\n"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (gzip.compress(ROW * 500)[:-9], "is cut"),
        (gzip.compress(ROW) + gzip.compress(SERVER_ERROR), "broken row: Code: 159"),
        (gzip.compress(ROW) + gzip.compress(ROW * 500)[:-9], "is cut"),
        (gzip.compress(ROW) + SERVER_ERROR, "is damaged"),
        (ROW[:-3], "is cut"),
        (b"", "is empty"),
        (gzip.compress(b""), "is empty"),
        (gzip.compress(ROW + SERVER_ERROR), "broken row: Code: 159"),
        (gzip.compress(ROW[:-14] + SERVER_ERROR), "broken row"),  # inside the snapshot time
        (ROW.replace(b"12", b"?"), "broken row"),
    ],
)
def test_a_cut_or_failed_answer_never_replaces_the_fresh_catalog(
    tmp_path, monkeypatch, answer, reason
):
    output = tmp_path / "fresh.db"
    monkeypatch.setattr(fresh_builder, "fetch_bytes", lambda *_: gzip.compress(ROW))
    fresh_builder.main(["--output", str(output)])
    before = output.read_bytes()
    monkeypatch.setattr(
        fresh_builder,
        "fetch_bytes",
        lambda address, *_: answer if "%20%3D%203%20" in address else ROW,  # the fourth part
    )
    with pytest.raises(Unavailable, match=reason):
        fresh_builder.main(["--output", str(output)])
    assert output.read_bytes() == before


def test_fresh_build_writes_a_searchable_file_from_fake_parts_without_a_network(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(fresh_builder, "fetch_bytes", lambda *_: ROW)
    output, dump = tmp_path / "fresh.db", tmp_path / "repositories.tsv.gz"
    monkeypatch.setenv("BUILTALREADY_REPOSITORIES", str(dump))
    old = (1, "New/PdfCut", "old row", None, 11, None, None, "2026-01-01 10:00:00", False)
    tiny = (2, "o/pdftiny", "join\tpdf\nfiles", "pdf", 14, "mit", "Go", "2026-01-01", None)
    big = (3, "o/pdfbig", "pdf for the main catalog", "", 900, "", "", "", False)
    repositories.write(dump, [old, tiny, big])
    fresh_builder.main(["--output", str(output)])
    found = catalog.search_catalog([{"pdf"}], None, output, catalog.STARLESS)
    by_name = {candidate["name"]: candidate for candidate in found}
    assert set(by_name) == {"new/pdfcut", "o/pdftiny"}  # the newer row of a repository wins
    assert by_name["new/pdfcut"]["catalog"]["archived"]
    assert by_name["o/pdftiny"]["description"] == "join pdf files"
    assert catalog.metadata(output)["last_snapshot"] == "2026-11-19 09:00:00"


def test_fresh_query_keeps_small_repositories_only_with_a_recent_push(monkeypatch):
    """The dump's rule: under 50 stars only with a push since 2024-10-22 (no old small rows)."""
    sent = []
    monkeypatch.setattr(
        fresh_builder, "fetch_bytes", lambda address, *_: sent.append(address) or ROW
    )
    fresh_builder._fresh_part(3, 10)
    query = urllib.parse.unquote(sent[0].removeprefix(fresh_builder.FRESH_ADDRESS))
    assert "WHERE y >= 10 AND NOT f AND (y >= 50 OR p >= '2024-10-22') FORMAT" in query


def test_fresh_part_unzips_gzip_within_the_limit(monkeypatch):
    """A gzip body is unpacked; if the unpacked size passes `UNPACKED_MAX` (a zip bomb) it does
    not count as read."""
    body = gzip.compress(b"a/b\tshort\n" * 100)
    monkeypatch.setattr(fresh_builder, "fetch_bytes", lambda *_: body)
    assert fresh_builder._fresh_part(0, 10).startswith("a/b\tshort")
    monkeypatch.setattr(fresh_builder, "fetch_bytes", lambda *_: body + body)
    assert fresh_builder._fresh_part(0, 10) == "a/b\tshort\n" * 200  # every gzip member counts
    monkeypatch.setattr(fresh_builder, "UNPACKED_MAX", 1500)  # the limit holds for their sum
    with pytest.raises(Unavailable, match="exceeds"):
        fresh_builder._fresh_part(0, 10)
    monkeypatch.setattr(fresh_builder, "UNPACKED_MAX", 50)
    with pytest.raises(Unavailable, match="exceeds"):
        fresh_builder._fresh_part(0, 10)


def test_the_latest_snapshot_is_noted_whatever_the_order_of_the_rows():
    row = "{}\tx\t\t12\tmit\tGo\t2026-11-01\t0\t{}"
    lines = [row.format("n/a", "2026-11-19 09:00:00"), row.format("n/b", "2026-11-18 01:00:00")]
    metadata = {}
    assert len(list(fresh_builder.fresh_rows("\n".join(lines) + "\n", set(), metadata))) == 2
    assert metadata["last_snapshot"] == "2026-11-19 09:00:00"


def test_a_row_that_moves_up_is_not_listed_twice_when_its_name_has_capitals():
    rows = [factories.candidate(f"o/{i}", sources=["hn"]) for i in range(channels.FIRST)]
    below = factories.candidate("Owner/Tool", sources=["hn"], stars=7)
    slot = [factories.candidate("Owner/Tool", sources=["fresh"])]
    placed = channels.place([*rows, below], slot)
    (moved,) = [row for row in placed if row["name"] == "Owner/Tool"]
    assert moved["stars"] == 7 and moved["sources"] == ["hn", "fresh"]


def test_rows_of_the_dump_keep_the_capitals_of_their_names(monkeypatch, tmp_path):
    dump = tmp_path / "dump"
    dump.touch()
    monkeypatch.setenv("BUILTALREADY_REPOSITORIES", str(dump))
    monkeypatch.setattr(fresh_builder, "_fresh_part", lambda *_: "")
    monkeypatch.setattr(fresh_builder, "fresh_rows", lambda *_: [])
    monkeypatch.setattr(fresh_builder.catalog, "names", lambda: {"o/known"})
    rows = [(1, "Owner/Tool", "text"), (2, "O/Known", "text")]
    monkeypatch.setattr(fresh_builder.repositories, "rows", lambda *_, **__: rows)
    assert list(fresh_builder._rows(10, {})) == [("Owner/Tool", "text")]
