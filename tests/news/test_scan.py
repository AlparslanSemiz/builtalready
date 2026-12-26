"""The weekly news scan: rejection, ranking, `[[in_house]]` matching and the command (no network;
the feeds and GraphQL are fakes)."""

import json
import re
from datetime import UTC, date, datetime, timedelta

import pytest

from builtalready.news import feeds, rules, scan
from tests.conftest import stops

TODAY = date(2026, 12, 16)


def _node(name: str, **extra) -> dict:
    base = {
        "nameWithOwner": name,
        "description": "Small fast tool for terminal sessions",
        "stargazerCount": 500,
        "pushedAt": "2026-12-15T00:00:00Z",
        "createdAt": "2026-12-01T00:00:00Z",
        "isArchived": False,
        "isFork": False,
        "licenseInfo": {"spdxId": "MIT"},
        "primaryLanguage": {"name": "Go"},
        "repositoryTopics": {"nodes": [{"topic": {"name": "cli"}}]},
        "releases": {"totalCount": 3},
        "forkCount": 40,
    }
    return base | extra


def _candidate(name: str = "o/r", source: tuple = ("trending",), **extra) -> dict:
    return rules.candidate(_node(name, **extra)) | {"sources": list(source)}


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"isFork": True}, "fork"),
        ({"isArchived": True}, "archived"),
        ({"description": " "}, "no description"),
        ({"licenseInfo": None}, "no license"),
        ({"description": "A curated list of parsers"}, "list or course repository"),
        (
            {"repositoryTopics": {"nodes": [{"topic": {"name": "tutorial"}}]}},
            "list or course repository",
        ),
        ({"nameWithOwner": "o/Awesome-go"}, "list or course repository"),
        (
            {"stargazerCount": 9000, "releases": {"totalCount": 0}, "forkCount": 10},
            "possibly inflated stars",
        ),
        (
            {"stargazerCount": 9000, "repositoryTopics": {"nodes": []}, "forkCount": 1},
            "possibly inflated stars",
        ),
        ({"stargazerCount": 9000, "repositoryTopics": {"nodes": []}, "forkCount": 400}, None),
        (
            {
                "stargazerCount": 9000,
                "releases": {"totalCount": 0},
                "forkCount": 10,
                "createdAt": "2026-01-01T00:00:00Z",
            },
            None,
        ),
        ({"stargazerCount": 1400, "releases": {"totalCount": 0}, "forkCount": 1}, None),
        ({"licenseInfo": {"spdxId": "NOASSERTION"}}, None),
        (
            {
                "stargazerCount": 50000,
                "releases": {"totalCount": 0},
                "forkCount": 1,
                "createdAt": "2026-05-01T00:00:00Z",
            },
            None,
        ),
    ],
)
def test_rejection_reason(extra, reason):
    node = _node(extra.pop("nameWithOwner", "o/r"), **extra)
    assert rules.reason_of(rules.candidate(node), TODAY) == reason


def test_candidate_link_comes_only_from_the_validated_name():
    assert _candidate(url="javascript:x")["url"] == "https://github.com/o/r"
    with pytest.raises(ValueError, match="malformed repository name"):
        rules.candidate(_node("../x"))


def test_rank_is_not_by_stars_but_by_source_content_newness_and_recency():
    in_order = rules.rank_all(
        [
            _candidate(
                "old/dev", stargazerCount=90000, forkCount=5000, createdAt="2020-01-01T00:00:00Z"
            ),
            _candidate("stale/push", pushedAt="2026-01-01T00:00:00Z"),
            _candidate(
                "weak/content", description="x", repositoryTopics=None, primaryLanguage=None
            ),
            _candidate(
                "weak/quality",
                licenseInfo={"spdxId": "NOASSERTION"},
                releases={"totalCount": 0},
                forkCount=0,
            ),
            _candidate("new/good"),
            _candidate("two/sources", ("trending", "show-hn"), stargazerCount=10),
        ],
        TODAY,
    )
    assert [a["name"] for a in in_order][:2] == ["two/sources", "new/good"]
    assert {a["name"] for a in in_order[2:]} == {
        "old/dev",
        "stale/push",
        "weak/content",
        "weak/quality",
    }
    assert all(a["score"] < in_order[1]["score"] for a in in_order[2:])


def test_unknown_license_lowers_the_quality():
    known = rules.score(_candidate(), 1, TODAY)
    assert rules.score(_candidate(licenseInfo={"spdxId": "NOASSERTION"}), 1, TODAY) < known


def test_in_house_query_needs_all_terms_and_a_single_term_must_be_in_the_name():
    candidates = [
        _candidate("a/logcut", description="fast log parsing"),
        _candidate("b/other", description="log tool"),
        _candidate("c/x", description="pyinfra x"),
    ]
    in_house = [{"name": "daily", "queries": ["log parser", "pyinfra", "zzz"]}]
    dictionary = {"filler": [], "languages": {}, "synonyms": {}}
    found = rules.relevant_to(candidates, in_house, dictionary)
    assert [(b["name"], b["query"]) for b in found] == [("a/logcut", "log parser")]
    assert found[0]["url"] == "https://github.com/a/logcut"


def _fixed(read):
    return lambda *_: read


@pytest.fixture
def fake(monkeypatch):
    """Two sources and a third that fails, and a GraphQL fake: `x/old` moved to a new name,
    `y/missing` is not on GitHub, `z/unmeasured` could not be measured. The in-house record is
    fixed."""
    read = {
        "trending": feeds.FeedResult(
            5, ["a/good", "x/old", "y/missing", "z/unmeasured", "l/unlicensed"], []
        ),
        "show-hn": feeds.FeedResult(
            2,
            ["X/new"],
            [
                {"name": "gitlab.com/g/p", "url": "https://gitlab.com/g/p", "description": "tool"},
                {"name": "a]b", "url": "", "description": ""},
            ],
        ),
    }
    sources = {name: _fixed(o) for name, o in read.items()}

    def fail(*_):
        raise feeds.Unavailable("HTTP 503")

    monkeypatch.setattr(scan, "SOURCES", sources | {"console.dev": fail})
    nodes = {
        "a/good": _node("a/good", description="fast log parser [tick](javascript:x)"),
        "x/old": _node("X/new"),
        "x/new": _node("X/new"),
        "y/missing": None,
        "l/unlicensed": _node("l/unlicensed", licenseInfo=None),
    }

    def answer(query: str) -> dict:
        asked = re.findall(r'(r\d+): repository\(owner: "([^"]+)", name: "([^"]+)"', query)
        names = {alias: f"{owner}/{name}".lower() for alias, owner, name in asked}
        data = {alias: nodes[name] for alias, name in names.items() if name in nodes}
        gone = [alias for alias, node in data.items() if node is None]
        return {"data": data, "errors": [{"type": "NOT_FOUND", "path": [alias]} for alias in gone]}

    monkeypatch.setattr(scan.net, "is_installed", lambda: True)
    monkeypatch.setattr(scan.github_batch, "answer", answer)
    monkeypatch.setattr(
        scan.own_registry,
        "load",
        lambda: {"in_house": [{"name": "daily", "queries": ["log parser"]}]},
    )


def test_scan_merges_rejects_finds_relevant_ones_and_remembers_them(fake):
    s = scan.scan(7, datetime(2026, 12, 16, tzinfo=UTC))
    assert [(a["name"], a["sources"]) for a in s["best"]] == [
        ("X/new", ["show-hn", "trending"]),
        ("a/good", ["trending"]),
    ]
    assert s["rejected"] == {"not on GitHub": 1, "no license": 1}
    assert s["sources"]["trending"]["rejected"] == 2 and s["unmeasured"] == 1
    assert s["sources"]["console.dev"] == {
        "stated": 0,
        "repo": 0,
        "rejected": 0,
        "failed": True,
        "note": "HTTP 503",
    }
    assert [i["name"] for i in s["relevant"]] == ["a/good"]
    assert not scan.seen_path().exists()  # only what was shown counts as seen
    assert scan.remember(s) == ""
    assert json.loads(scan.seen_path().read_text())["seen"] == {
        "a/good": "2026-12-16",
        "x/new": "2026-12-16",
    }
    second = scan.scan(7, datetime(2026, 12, 17, tzinfo=UTC))
    assert (second["best"], second["previously_shown"]) == ([], 2)


def test_a_relevant_tool_below_the_best_ones_is_shown_once_too(fake, monkeypatch):
    """It stands in the report as "relevant to your own tools", so it was seen."""
    monkeypatch.setattr(scan.report, "FIRST", 1)
    first = scan.scan(7, datetime(2026, 12, 16, tzinfo=UTC))
    assert [tool["name"] for tool in first["best"]] == ["X/new"]
    assert [tool["name"] for tool in first["relevant"]] == ["a/good"]
    scan.remember(first)
    assert scan.scan(7, datetime(2026, 12, 17, tzinfo=UTC))["relevant"] == []


def test_broken_seen_record_counts_as_missing_and_old_entries_are_pruned(fake):
    scan.seen_path().parent.mkdir(parents=True)
    scan.seen_path().write_text("{broken")
    assert scan.scan(7, datetime(2026, 12, 16, tzinfo=UTC))["notes"] == [
        "the record of seen items is broken, ignored"
    ]
    scan.seen_path().write_text(json.dumps({"seen": {"a/good": "2024-01-01"}}))
    s = scan.scan(7, datetime(2026, 12, 16, tzinfo=UTC))
    assert len(s["best"]) == 2
    scan.remember(s)
    assert "2024-01-01" not in scan.seen_path().read_text()


def test_command_writes_escaped_markdown_to_the_file_and_exits_with_3(fake, tmp_path, capsys):
    file = tmp_path / "report.md"
    with pytest.raises(SystemExit) as exit_info:
        scan.main(["--output", str(file)])
    text = file.read_text()
    assert exit_info.value.code == 3 and capsys.readouterr().out == ""
    assert "[X/new](https://github.com/X/new)" in text and "\\[tick\\]\\(javascript:x\\)" in text
    assert "| console.dev | 0 | 0 | 0 | failed: HTTP 503 |" in text
    assert "you built this yourself" in text and "a\\]b" in text


def test_a_repository_without_measures_makes_the_run_incomplete(fake, monkeypatch, capsys):
    answered = {name: read for name, read in scan.SOURCES.items() if name != "console.dev"}
    monkeypatch.setattr(scan, "SOURCES", answered)
    with pytest.raises(SystemExit) as exit_info:
        scan.main(["--json"])
    shown = json.loads(capsys.readouterr().out)
    assert shown["unmeasured"] == 1 and not any(s["failed"] for s in shown["sources"].values())
    assert exit_info.value.code == 3


def test_tools_that_could_not_be_shown_come_again(fake, tmp_path, monkeypatch, capsys):
    with stops(capsys, "no folder"):
        scan.main(["--output", str(tmp_path / "missing" / "report.md")])
    with stops(capsys, "cannot write"):
        scan.main(["--output", str(tmp_path)])  # a folder
    file = tmp_path / "report.json"
    with pytest.raises(SystemExit):
        scan.main(["--json", "--output", str(file)])
    assert len(json.loads(file.read_text())["best"]) == 2
    monkeypatch.setattr(scan.disk_cache, "write", lambda *_: "could not write the cache (OSError)")
    with pytest.raises(SystemExit):
        scan.main(["--json", "--output", str(file)])
    assert "seen items: could not write" in capsys.readouterr().err


def test_command_json_and_exit_code_1_when_all_sources_fail(monkeypatch, capsys):
    def fail(*_):
        raise feeds.Unavailable("HTTP 503")

    monkeypatch.setattr(scan, "SOURCES", {"a": fail, "b": fail})
    monkeypatch.setattr(scan.own_registry, "load", lambda: {"in_house": []})
    with pytest.raises(SystemExit) as exit_info:
        scan.main(["--json", "--days", "3"])
    assert exit_info.value.code == 1
    assert json.loads(capsys.readouterr().out)["day"] == 3


def test_measure_works_in_chunks_a_failed_request_leaves_its_names_unmeasured(monkeypatch):
    requests = []

    def answer(query: str) -> dict:
        requests.append(query)
        if len(requests) == 2:
            return {}
        errors = [{"type": "NOT_FOUND", "path": ["r1"]}, {"type": "FORBIDDEN", "path": ["r2"]}]
        data = {"r0": {"nameWithOwner": "a/0"}, "r1": None, "r2": None}
        return {"data": data, "errors": errors}

    monkeypatch.setattr(scan.github_batch, "answer", answer)
    monkeypatch.setattr(scan.net, "is_installed", lambda: True)
    names = [f"A/{i}" for i in range(scan.CHUNK + 1)]
    metric = scan.measure(names)
    assert len(requests) == 2 and "forkCount" in requests[0] and '"A"' in requests[0]
    assert f'name: "{scan.CHUNK}"' not in requests[0]
    assert (metric["a/0"], metric["a/1"], f"a/{scan.CHUNK}" in metric) == (
        {"nameWithOwner": "a/0"},
        None,
        False,
    )
    assert "a/2" not in metric  # it is on GitHub, but we may not read it
    monkeypatch.setattr(scan.net, "is_installed", lambda: False)
    assert scan.measure(names) == {}


def test_a_repository_created_today_can_be_inflated():
    """Its age is 0 days; it is measured as one."""
    born = {"createdAt": f"{TODAY}T00:00:00Z", "forkCount": 0, "releases": {"totalCount": 0}}
    assert rules.is_inflated(_candidate(stargazerCount=100_000, **born), TODAY)
    assert not rules.is_inflated(_candidate(stargazerCount=1, **born), TODAY)


def test_a_source_that_does_not_apply_is_no_failure(fake, monkeypatch, capsys):
    """Without a fresh catalog every run would else end as incomplete."""

    def no_catalog(*_):
        raise scan.net.NotApplicable("no fresh catalog")

    monkeypatch.setattr(scan, "SOURCES", {"fresh": no_catalog})
    scan.main(["--json"])  # exit code 0
    source = json.loads(capsys.readouterr().out)["sources"]["fresh"]
    assert not source["failed"] and source["note"] == "not applicable: no fresh catalog"


@pytest.mark.parametrize(
    ("days", "factor"), [(30, 1.0), (31, 0.75), (180, 0.75), (181, 0.5)], ids=str
)
def test_the_last_push_lowers_the_score_in_steps(days, factor):
    def score(days_before):
        pushed = f"{TODAY - timedelta(days=days_before)}T00:00:00Z"
        return rules.score(_candidate(pushedAt=pushed), 1, TODAY)

    assert score(days) == pytest.approx(score(0) * factor)


def test_stars_break_a_tie():
    few, many = (_candidate(f"o/{n}", stargazerCount=n) for n in (100, 101))
    assert rules.rank_all([few, many], TODAY) == [many, few]


@pytest.mark.parametrize("days", ["0", "31", "99", "-1", "x", "1.5"])
def test_a_wrong_window_names_the_range_and_not_every_number(capsys, days):
    with stops(capsys, "argument --days: give a whole number, 1 to 30\n"):
        scan.main([f"--days={days}"])
