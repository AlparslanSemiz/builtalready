"""Enrichment and registry matching of the search (the network is fake): ecosyste.ms and deps.dev
do not stop at the first errors, the "In your registry" heading counts only the shown candidates
and does not match on common words, and the license note says "no license detected"."""

import datetime
import json
import os
import time
from typing import Any

import pytest

from builtalready.cli import find
from builtalready.core import candidate_rows
from builtalready.core.failures import Failures, Side
from builtalready.infra.net import Http, Unavailable
from builtalready.search import last_order, neighbors, own_registry_match
from builtalready.sources import enrich, remote_search
from builtalready.sources.local import catalog
from builtalready.sources.registries import deps_dev, ecosystems


def _repo(name, **extra):
    return {
        "full_name": name,
        "stargazers_count": 50,
        "description": "markdown link checker",
    } | extra


def _live(name):
    return candidate_rows.empty_candidate(name, f"https://github.com/{name}") | {
        "stars": 10,
        "sources": ["hn"],
    }


def unreachable(*_, **__):
    raise Unavailable("<urlopen error [Errno 8] nodename nor servname provided>")


def _repos(n):
    return [
        candidate_rows.candidate_from_repo(_repo(f"o/r{i}", language="Python")) for i in range(n)
    ]


def test_ecosystem_does_not_stop_at_the_first_errors_and_later_candidates_get_data(monkeypatch):
    def fetch(url, *_a, **_k):
        if any(f"o%2Fr{i}" in url for i in range(3)):
            raise Unavailable("HTTP Error 503")
        if "awesome" in url:
            return json.dumps({"categories": ["a", "b"]})
        return json.dumps([{"latest_release_published_at": "2026-12-01", "downloads": 7}])

    monkeypatch.setattr(remote_search, "fetch", fetch)
    candidates, unavailable = _repos(4), {}
    ecosystems.add_package_facts(candidates, unavailable)
    assert (
        len(unavailable) == 3
        and candidates[3]["awesome"] == 2
        and candidates[3]["monthly_downloads"] == 7
    )


def test_a_used_up_quota_is_one_note_and_nothing_more_is_asked_until_its_end(monkeypatch):
    asked = []

    def fetch(url, *_a, **_k):
        asked.append(url)
        raise Unavailable("429", None, Http(429, {"x-ratelimit-reset": str(int(end))}))

    end = time.time() + 900
    monkeypatch.setattr(remote_search, "fetch", fetch)
    unavailable: Failures = {}
    ecosystems.add_package_facts(_repos(8), unavailable)
    assert unavailable == {Side("ecosyste.ms", "quota"): ecosystems.QUOTA_NOTE}
    count = len(asked)
    ecosystems.add_package_facts(_repos(8), unavailable)
    assert len(asked) == count and ecosystems.QUOTA["end"] == int(end)


def test_facts_stay_on_disk_and_an_old_record_helps_when_the_quota_is_used_up(
    monkeypatch, tmp_path
):
    asked, dates = [], {"latest_release_published_at": "2026-12-01"}

    def fetch(url, *_a, **_k):
        asked.append(url)
        if len(asked) > 2:
            raise Unavailable("429", None, Http(429))
        return json.dumps({"categories": ["a"]} if "awesome" in url else [{"downloads": 7} | dates])

    monkeypatch.setattr(remote_search, "fetch", fetch)
    monkeypatch.setitem(ecosystems.STORE, "dir", None)
    ecosystems.enable(tmp_path / "facts")
    for _ in range(2):  # the second time nothing is asked
        (one,), notes = _repos(1), {}
        ecosystems.add_package_facts([one], notes)
        assert (one["monthly_downloads"], one["awesome"], notes, len(asked)) == (7, 1, {}, 2)
    week_ago = time.time() - ecosystems.KEEP - 60
    for file in (tmp_path / "facts").iterdir():
        os.utime(file, (week_ago, week_ago))
    (one,), notes = _repos(1), {}
    ecosystems.add_package_facts([one], notes)
    assert (one["monthly_downloads"], notes) == (7, {}) and len(asked) > 2


def test_score_errors_are_per_candidate_and_at_least_one_score_counts_as_examined(monkeypatch):
    def fetch(url, *_a, **_k):
        if "o%2Fr0" in url:
            raise Unavailable("HTTP Error 503")
        return json.dumps({"scorecard": {"overallScore": 7.5}})

    monkeypatch.setattr(remote_search, "fetch", fetch)
    candidates, examined, unavailable = _repos(2), [], {}
    deps_dev.score_all(candidates, examined, unavailable)
    assert candidates[1]["scorecard"] == "7.5" and examined == ["deps.dev"]
    assert list(unavailable) == [Side("deps.dev", "o/r0")]  # the source did not fail
    monkeypatch.setattr(
        remote_search, "fetch", lambda *_a, **_k: (_ for _ in ()).throw(Unavailable("503"))
    )
    examined, unavailable = [], {}
    deps_dev.score_all(_repos(2), examined, unavailable)
    assert examined == [] and unavailable == {"deps.dev": "503"}


def _tool(name, note, status="in_use"):
    return {"name": name, "url": f"https://github.com/o/{name}", "status": status, "note": note}


def test_registry_heading_counts_only_the_shown_candidates():
    data = {"tools": [_tool("ten", "x"), _tool("twenty", "y")]}
    candidates = [
        candidate_rows.empty_candidate(f"o/a{i}", f"https://github.com/o/a{i}") for i in range(25)
    ]
    candidates[3] = candidate_rows.empty_candidate("o/ten", "https://github.com/o/ten")
    candidates[20] = candidate_rows.empty_candidate("o/twenty", "https://github.com/o/twenty")
    result = {
        "candidates": candidates,
        "registry_matches": [],
        "sources_checked": [],
        "unavailable": {},
    }
    own_registry_match.mark(data, result)
    assert [m["name"] for m in result["registry_matches"]] == ["ten"]  # no 21st row
    assert candidates[20]["in_registry"] == "in_use"  # the mark is still set (--all, JSON)


def test_registry_search_does_not_match_on_common_words():
    data = {
        "tools": [
            _tool("runner", "Tool that runs a command when files change"),
            _tool("lychee", "Markdown link checker"),
        ]
    }
    common = "I need a tool that watches files and re-runs a command"
    assert own_registry_match.find_in_registry(data, common) == []
    assert [
        m["name"] for m in own_registry_match.find_in_registry(data, "markdown link checker")
    ] == ["lychee"]


def test_license_note_says_no_license_detected():
    candidate = candidate_rows.candidate_from_repo(_repo("o/r"))
    assert candidate["license"] == "none"
    notes = own_registry_match.quality_notes(candidate, datetime.date(2026, 12, 15))
    assert notes == ["no license detected"]


def test_move_check_reads_only_catalog_candidates_among_the_shown_ones(monkeypatch):
    """The move check (a GitHub request) goes only to a catalog candidate among the first rows
    of the table; a catalog candidate further down is not read."""
    read = []
    monkeypatch.setattr(enrich, "moved_repos", lambda candidates: read.extend(candidates) or [])
    candidates = [
        candidate_rows.empty_candidate(f"o/a{i}", f"https://github.com/o/a{i}") for i in range(20)
    ]
    for i in (2, 16):
        candidates[i]["catalog_stale"] = True
    result = {
        "candidates": candidates,
        "registry_matches": [],
        "sources_checked": [],
        "unavailable": {},
    }
    own_registry_match.mark({"tools": []}, result)
    assert [a["name"] for a in read] == ["o/a2"]


def test_marking_matches_the_table_and_a_moved_repo_and_license_come_from_the_package(monkeypatch):
    """After the ranking, display only: if the table says "in registry", the heading does too;
    an old catalog name that redirects to its new name matches the registry; an unclear license
    comes from the package record; the order does not change."""
    record = {
        "name": "import-linter",
        "url": "https://github.com/import-linter/import-linter",
        "status": "in_use",
        "note": "layer rules",
    }
    data = {"tools": [record]}
    old: dict = _live("seddonym/import-linter")
    old |= {"catalog_stale": True, "license": "NOASSERTION", "package_license": "BSD-2-Clause"}
    old["packages"] = [{"manager": "pypi", "name": "import-linter", "confirmed_by": "manifest"}]
    live = _live("import-linter/import-linter")
    read = []

    def github(path, param=None, raw=False):
        read.append(path)
        return json.dumps({"full_name": "import-linter/import-linter"})

    monkeypatch.setattr(remote_search, "github", github)
    result = {
        "candidates": [old, live],
        "registry_matches": [],
        "sources_checked": [],
        "unavailable": {},
    }
    own_registry_match.mark(data, result)
    assert read == ["repos/seddonym/import-linter"]  # the live (not stale) candidate is not read
    assert [a["name"] for a in result["candidates"]] == ["seddonym/import-linter", live["name"]]
    assert old["in_registry"] == live["in_registry"] == "in_use"
    assert "moved: import-linter/import-linter" in old["quality_notes"]
    assert (
        old["license"] == "BSD-2-Clause (package record)"
        and "unclear license" not in old["quality_notes"]
    )
    assert [m["name"] for m in result["registry_matches"]] == ["import-linter"]  # once
    assert "In your registry:" in find.table(result | {"query": "x", "model": ""})


@pytest.mark.parametrize(
    ("proof", "expected"), [("manifest", "MIT (package record)"), (None, "none")]
)
def test_a_missing_license_comes_only_from_a_confirmed_package(proof, expected):
    row: dict[str, Any] = {**_live("delucis/astro-og-canvas")} | {
        "license": "none",
        "package_license": "MIT",
    }
    row["packages"] = [{"manager": "npm", "name": "astro-og-canvas", "confirmed_by": proof}]
    result = {"candidates": [row], "registry_matches": [], "sources_checked": [], "unavailable": {}}
    own_registry_match.mark({"tools": []}, result)
    assert row["license"] == expected
    assert ("no license detected" in row["quality_notes"]) == (proof is None)


def test_registry_match_needs_half_of_the_terms_and_a_neighbor_error_keeps_the_topics(monkeypatch):
    record = {"name": "k", "url": "https://k.dev", "status": "in_use", "note": "alpha bravo"}
    data = {"tools": [record]}
    assert (
        own_registry_match.find_in_registry(data, "alpha charlie delta") == []
    )  # one term of three is not enough
    assert [m["name"] for m in own_registry_match.find_in_registry(data, "alpha bravo delta")] == [
        "k"
    ]
    monkeypatch.setattr(catalog.ranking, "neighbor_topics", lambda *_: ["sandbox"])
    monkeypatch.setattr(neighbors, "scan_topic", unreachable)
    unavailable: dict = {}
    notes = neighbors.ScanNotes(examined=[], unavailable=unavailable, absent=[])
    assert neighbors.scan_neighbors("q", {}, [{"q"}], notes) == ["sandbox"]
    assert "neighbor" in unavailable


def test_marking_labels_a_mirror_and_names_its_home_without_moving_any_row():
    copy = candidate_rows.candidate_from_repo(
        _repo("x/foot", description="Unofficial Mirror: a terminal",
              homepage="https://codeberg.org/dnkl/foot/")
    )  # fmt: skip
    real = candidate_rows.candidate_from_repo(
        _repo("o/term", homepage="https://codeberg.org/o/term")
    )
    result = {"candidates": [copy, real], "registry_matches": [], "sources_checked": [],
              "unavailable": {}}  # fmt: skip
    own_registry_match.mark({"tools": []}, result)
    assert [c["name"] for c in result["candidates"]] == ["x/foot", "o/term"]
    assert copy["home"] == "https://codeberg.org/dnkl/foot"
    assert "unofficial mirror, lives at https://codeberg.org/dnkl/foot" in copy["quality_notes"]
    assert "home" not in real and "mirror" not in real["quality_notes"]


def test_a_scorecard_that_fails_in_the_last_step_is_a_note_per_row(monkeypatch):
    """Every read of the late rows fails: the source did not fail as a whole, the rows did."""

    def failing(_repo):
        raise Unavailable("timed out")

    monkeypatch.setattr(deps_dev, "scorecard", failing)
    monkeypatch.setattr(last_order.package_names, "add", lambda *_: None)
    result = {"candidates": _repos(2), "unavailable": {}}
    last_order._facts(result, [])
    assert result["unavailable"] == {
        Side("deps.dev", "o/r0"): "timed out",
        Side("deps.dev", "o/r1"): "timed out",
    }


def test_a_match_in_another_language_says_so_in_one_warning():
    """Seen in a real run: the audio editor tenacity stood among Python retry libraries."""
    rows = [
        _live("o/audio") | {"language": "C++", "match": "yes"},
        _live("o/retry") | {"language": "Python", "match": "yes"},
        _live("o/part") | {"language": "C++", "match": "part"},
    ]
    result = {"query": "retry http requests in python", "candidates": rows, "registry_matches": []}
    own_registry_match.mark({"tools": []}, result)
    note = "written in C++ (the need names python)"
    assert [note in str(row["quality_notes"]).split(", ") for row in rows] == [True, False, False]
