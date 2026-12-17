"""The hub index in the product: slot mode (the first 3 rows do not change, live verification,
"in N lists"); neighbors only in a judged or deep run; with no file or the key off, the result
equals one without the index."""

import contextlib
import json
import threading

import pytest

from builtalready.builders import hub_builder, hub_indexing
from builtalready.cli import find
from builtalready.core.hub_text import Row
from builtalready.core.parsing import empty_candidate
from builtalready.infra import net
from builtalready.infra.net import Unavailable
from builtalready.search import channels, pipeline, slots
from builtalready.sources import hub_index
from tests.conftest import SHARED, fake_github
from tests.conftest import source_row as _s


def _small_index(tmp_path, rows):
    path = tmp_path / "index.db"
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        hub_index.write(b, "h", hub_index.Hub("h", "https://h", "k", ""), rows)
        hub_indexing.index_hubs(b, tmp_path / "no-catalog.db")
    return path


def _result(n):
    candidates = [
        {"name": f"o/a{i}", "url": f"https://github.com/o/a{i}", "sources": ["x"]} for i in range(n)
    ]
    return {"candidates": candidates, "unavailable": {}, "sources_checked": []}


ORDERED = [  # come in this order for the query "backup" (term frequency)
    _s("B", "d0", "https://github.com/o/d0", "backup backup backup backup"),
    _s("B", "d1", "https://github.com/o/d1", "backup backup backup"),
    _s("B", "w", "https://w.example/x", "backup backup"),
    _s("B", "d2", "https://github.com/o/d2", "backup tool"),
    _s("B", "d3", "https://github.com/o/d3", "backup tool for files"),
]


@pytest.mark.parametrize("length", [12, 5, 0])
def test_only_proven_candidates_enter_the_slot_and_the_first_rows_stay(
    monkeypatch, tmp_path, length
):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(_small_index(tmp_path, ORDERED)))
    call = fake_github(monkeypatch, archived={"o/d0"}, absent={"o/d1"})
    result = _result(length)
    before = [a["name"] for a in result["candidates"]]
    slots.add(result, "backup")
    names = [a["name"] for a in result["candidates"]]
    spot = min(length, channels.FIRST - channels.QUOTA["dir"])
    assert names[:spot] == before[:spot] and names[spot + 2 :] == before[spot:]  # first rows stay
    assert names[spot : spot + 2] == ["o/d0", "o/d2"]  # d1 gave 404: dropped, the next one came
    assert call == ["o/d0", "o/d1", "o/d2"]  # as many as the slot needs, at most 3
    d0 = result["candidates"][spot]
    assert d0["archived"] and d0["stars"] == 10 and d0["extra_channel"]
    assert result["unverified"] == [{"name": "w.example/x/", "url": "https://w.example/x"}]
    assert result["not_found"] == ["o/d1"] and "hub-index" in result["sources_checked"]


def test_unverified_candidate_does_not_enter_the_slot_or_push_the_list(monkeypatch, tmp_path):
    rows = [*ORDERED, _s("B", "on", "http://open.example", "backup " * 6)]  # at the front, http
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(_small_index(tmp_path, rows)))
    fake_github(monkeypatch, error={"o/d0"})  # quota or network: 502
    result = _result(12)
    slots.add(result, "backup")
    assert [a["name"] for a in result["candidates"]][8:11] == ["o/d1", "o/d2", "o/a8"]
    assert "repos/o/d0" in result["unavailable"]  # the verification note goes to the result
    assert result["unverified"] == [
        {"name": "o/d0", "url": ""},  # the link only from the address the verification returned
        {"name": "w.example/x/", "url": "https://w.example/x"},
    ]
    fake_github(monkeypatch, error={"o/d0", "o/d1", "o/d2", "o/d3"})
    result = _result(12)
    slots.add(result, "backup")
    assert result["candidates"] == _result(12)["candidates"] and len(result["unverified"]) == 3
    table = pipeline.render.table(
        result | {"query": "backup", "registry_matches": [], "model": ""}, []
    )
    assert "not in the list): o/d0, o/d1, [w.example/x/](https://w.example/x)\n" in table


def test_slot_does_nothing_when_the_index_is_off_or_the_file_is_missing(
    monkeypatch, index, tmp_path
):
    fake_github(monkeypatch)
    for key, file in (("0", index), ("", tmp_path / "missing.db")):
        monkeypatch.setenv("BUILTALREADY_HUBS", key)
        monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(file))
        result = _result(3)
        slots.add(result, "backup")
        slots.add_neighbors(result)
        assert result == _result(3)


def test_a_broken_index_file_adds_a_note_and_leaves_the_list_unchanged(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    hub_builder.open_copy(index).close()  # FTS dropped: "being built"
    result = _result(3)
    slots.add(result, "backup")
    assert (
        result["candidates"] == _result(3)["candidates"] and "hub-index" in result["not_applicable"]
    )


def test_list_count_for_every_candidate(index):
    candidates = [
        {"name": "Restic/Restic", "url": "x"},
        {"name": "borg", "url": "https://www.borgbackup.org/"},
        {"name": "no/such", "url": "y"},
    ]
    hub_index.list_counts(candidates, index)
    assert [a.get("listed_in") for a in candidates] == [2, 2, None]


def test_neighbors_add_only_proven_github_neighbors_to_the_pool(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)
    result = _result(0)
    result["candidates"] = [{"name": "restic/restic", "url": "https://github.com/restic/restic"}]
    slots.add_neighbors(result)
    assert result["hub_neighbors"] == ["kopia/kopia"]  # borg is not on GitHub: no neighbor
    assert result["candidates"][-1]["sources"] == ["hub neighbor: restic/restic"]
    assert result["candidates"][-1]["extra_channel"]  # not counted in the incompleteness decision
    for bad in ({"absent": {"kopia/kopia"}}, {"error": {"kopia/kopia"}}):  # 404 or unreadable
        fake_github(monkeypatch, None, **bad)
        result["candidates"] = result["candidates"][:1]
        slots.add_neighbors(result)
        assert result["hub_neighbors"] == [] and len(result["candidates"]) == 1


def test_scan_adds_the_index_slots_and_keeps_the_top_rows(
    monkeypatch, empty_network, index, tmp_path
):
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "no-catalog.db"))
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)
    with_index = pipeline.scan("backup")
    assert "hub-index" in with_index["sources_checked"]
    assert [a["name"] for a in with_index["candidates"]] == ["restic/restic", "kopia/kopia"]
    assert with_index["unverified"] == [{"name": "borgbackup.org", "url": "https://borgbackup.org"}]
    monkeypatch.setenv("BUILTALREADY_HUBS", "0")
    assert "hub-index" not in pipeline.scan("backup")["sources_checked"]


def test_scan_adds_neighbors_only_in_a_judged_or_deep_run(monkeypatch, empty_network):
    call = []
    monkeypatch.setattr(pipeline.slots, "add_neighbors", lambda s: call.append(s["query"]))
    monkeypatch.setattr(pipeline.web_search, "add", lambda *_: None)
    pipeline.scan("backup")
    assert call == []
    pipeline.scan("backup", model=pipeline.expansion.ModelPlan(deep=True))
    assert call == ["backup"]


def test_slot_writes_the_list_count_to_a_listed_candidate(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)
    result = _result(0)
    result["candidates"] = [{"name": "restic/restic", "url": "https://github.com/restic/restic"}]
    slots.add(result, "backup")
    assert (
        result["candidates"][0]["listed_in"] == 2
        and result["candidates"][0]["name"] == "restic/restic"
    )


def test_a_full_slot_verifies_no_other_candidate(monkeypatch, tmp_path):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(_small_index(tmp_path, ORDERED)))
    call = fake_github(monkeypatch)
    result = _result(3)
    slots.add(result, "backup")
    assert call == ["o/d0", "o/d1"] and len(result["candidates"]) == 5
    assert "unverified" not in result  # no non-GitHub candidate in the examined window


def test_index_work_runs_concurrently_with_the_other_enrichment_of_the_product(monkeypatch, index):
    """The verification of the index and `beside` (the deps.dev score) run at the same time:
    each waits for the other."""
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    index_started, side_started = threading.Event(), threading.Event()
    seen = []

    def read(path, *_, **__):
        index_started.set()
        seen.append(side_started.wait(5))
        return json.dumps({"full_name": path.removeprefix("repos/"), "stargazers_count": 1})

    def side():
        side_started.set()
        seen.append(index_started.wait(5))

    monkeypatch.setattr(slots.enrich.remote_search, "read_github", read)
    result = _result(3)
    slots.add(result, "backup", beside=side)
    assert seen and all(seen) and len(result["candidates"]) == 5


@pytest.mark.usefixtures("empty_network")
def test_index_candidates_do_not_hide_an_incomplete_result(monkeypatch, index, tmp_path, capsys):
    """The product found no candidate and a source could not be scanned: the result is
    incomplete (exit code 3) even if the candidates of the index fill the list. The decision is
    made on the list before the index."""
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "no-catalog.db"))
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)

    def off(*_):
        raise Unavailable("hn off")

    monkeypatch.setattr(pipeline.remote_search, "search_hn", off)
    with pytest.raises(SystemExit) as exit_info:
        find.main(["backup"])
    output = capsys.readouterr().out
    assert exit_info.value.code == find.INCOMPLETE_EXIT and "restic/restic" in output
    assert output.startswith("INCOMPLETE RESULT: hn unavailable")


def test_a_renamed_repo_shows_once_and_the_list_counts_merge(monkeypatch, tmp_path):
    """The old name in the index (11ty/eleventy) turns into the new name (11ty/buildawesome) on
    verification: the candidate that is already in the list under the new name shows once, and
    "in N lists" merges the lists of both names (h1 and its copy h2 count once; a row whose
    address equals its section address is not counted)."""
    path = tmp_path / "index.db"
    old, new = "https://github.com/11ty/eleventy", "https://github.com/11ty/buildawesome"
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        hubs = (("h1", old, SHARED), ("h2", old, SHARED), ("h3", new, []), ("x/stars", new, []))
        for hub, address, shared in hubs:  # x/stars: a stars dump, not counted
            rows = [
                *shared,
                _s("SSG", "e", address, "static site generator"),
                _s("SSG", "w", "https://w.example/x", "static site generator site"),
            ]
            hub_index.write(b, hub, hub_index.Hub(hub, "https://h", "k", ""), rows)
        section_row = Row("SSG", old, "e", old, "static site generator")
        hub_index.write(b, "h4", hub_index.Hub("h4", "https://h", "k", ""), [section_row])
        hub_indexing.index_hubs(b, tmp_path / "no-catalog.db")
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(path))
    fake_github(monkeypatch, new_name={"11ty/eleventy": "11ty/buildawesome"})
    result = _result(0)
    result["candidates"] = [
        {"name": "11ty/buildawesome", "url": new, "sources": []},
        {"name": "W", "url": "https://www.w.example/x/", "sources": []},
    ]
    slots.add(result, "static site generator")
    assert [a["name"] for a in result["candidates"]] == ["11ty/buildawesome", "W"]
    assert result["candidates"][0]["listed_in"] == 2 and "unverified" not in result
    result["candidates"] = [
        {"name": "o/front", "url": "https://github.com/o/front"},
        *result["candidates"],
    ]
    monkeypatch.setattr(slots.hub_index, "neighbors", lambda *_: ["11ty/eleventy"])
    slots.add_neighbors(result)
    assert result["hub_neighbors"] == [] and len(result["candidates"]) == 3


def test_two_index_candidates_that_turn_into_the_same_new_name_show_once(monkeypatch, tmp_path):
    rows = [
        _s("B", "a", "https://github.com/o/old", "backup backup"),
        _s("B", "b", "https://github.com/o/new", "backup"),
    ]
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(_small_index(tmp_path, rows)))
    fake_github(monkeypatch, new_name={"o/old": "o/new"})
    result = _result(0)
    slots.add(result, "backup")
    assert [a["name"] for a in result["candidates"]] == ["o/new"]


def test_slot_deduplication_ignores_letter_case(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)
    result = _result(0)
    result["candidates"] = [{"name": "Restic/Restic", "url": "https://github.com/Restic/Restic"}]
    slots.add(result, "backup")
    assert [a["name"].lower() for a in result["candidates"]].count("restic/restic") == 1


def test_neighbors_come_from_the_first_two_candidates_at_most_three_each(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)
    monkeypatch.setattr(
        slots.hub_index, "neighbors", lambda tool: [f"{tool.split('/')[1]}/k{i}" for i in range(5)]
    )
    result = _result(3)
    slots.add_neighbors(result)
    assert result["hub_neighbors"] == ["a0/k0", "a0/k1", "a0/k2", "a1/k0", "a1/k1", "a1/k2"]


def test_error_of_the_beside_job_goes_to_the_caller(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    fake_github(monkeypatch)

    def broken():
        raise ValueError("depsdev")

    with pytest.raises(ValueError, match="depsdev"):
        slots.add(_result(3), "backup", beside=broken)


def test_beside_job_still_runs_when_the_index_is_off(monkeypatch, index):
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))
    monkeypatch.setenv("BUILTALREADY_HUBS", "0")
    running = []
    slots.add(_result(3), "backup", mode="pool", beside=lambda: running.append(1))
    assert running == [1]


def test_live_verification_is_at_most_four_per_query_and_the_first_round_is_concurrent(
    monkeypatch, tmp_path, fresh
):
    """Candidates of the fresh catalog (slot 1) and of the index (slot 2) are never readable: the
    first round reads three candidates at the same time (each waits for the others), the total
    number of reads is `TO_VERIFY`, and the list does not move."""
    pdf = [_s("P", f"d{i}", f"https://github.com/o/d{i}", "pdf " * (5 - i)) for i in range(4)]
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(_small_index(tmp_path, [*SHARED, *pdf])))
    blocker, call = threading.Barrier(3, timeout=5), []

    def read(path, *_, **__):
        call.append(path)
        if len(call) <= 3:
            blocker.wait()  # a sequential read would raise BrokenBarrierError
        raise Unavailable("gh", None, net.Http(502))

    monkeypatch.setattr(slots.enrich.remote_search, "read_github", read)
    result = _result(12)
    slots.add(result, "split pdf")
    assert len(call) == slots.TO_VERIFY and result["candidates"] == _result(12)["candidates"]
    assert {"repos/o/d0", "repos/o/d1", f"repos/{fresh[0]}"} == set(call[:3])


def test_awesome_count_from_the_local_index_does_not_ask_the_remote_site(index, monkeypatch):
    """The awesome count comes from the local index (measured: one remote request took 34 s);
    with the index off, the site stays the fallback."""
    asked = []
    monkeypatch.setattr(
        slots.enrich, "_ecosystems", lambda address, kind=dict: asked.append(address)
    )
    monkeypatch.setattr(hub_index, "index_path", lambda: index)
    name = "restic/restic"
    candidates = [
        empty_candidate(a, f"https://github.com/{a}") | {"stars": 5} for a in (name, "o/absent")
    ]
    slots.local_list_counts(candidates)
    slots.enrich.ecosystem(candidates, {})
    assert [a["awesome"] for a in candidates] == [2, 0] and asked == []
    monkeypatch.setenv("BUILTALREADY_HUBS", "0")
    off = [empty_candidate(name, f"https://github.com/{name}") | {"stars": 5}]
    slots.local_list_counts(off)
    slots.enrich.ecosystem(off, {})
    assert "awesome" not in off[0] and len(asked) == 1 and "awesome.ecosyste" in asked[0]
