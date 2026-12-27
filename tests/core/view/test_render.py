"""Result table (pure): the first 15 candidates by default, short descriptions, repositories
missing on GitHub only as a count."""

import json
import unicodedata
from typing import Any, cast

import pytest

from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.failures import Part, Side
from builtalready.core.result import incomplete_reasons, note_no_model
from builtalready.core.texts.package_records import package_summary, usage_text
from builtalready.core.view import json_view, render
from tests import factories


def test_every_value_stands_under_its_own_heading():
    row = factories.candidate(
        "o/a", stars=11, last_push="2026-01-02", last_release="2026-03-04", license="MIT",
        monthly_downloads=5_000, open_issues=66, owner="person", scorecard=7.7,
        description="what it is", sources=["hn"],
    )  # fmt: skip
    lines = render.table(factories.result(row), []).splitlines()
    head = next(line for line in lines if line.startswith("| candidate"))
    line = next(line for line in lines if "o/a" in line)
    names, values = ([cell.strip() for cell in part.strip("|").split("|")] for part in (head, line))
    shown = dict(zip(names, values, strict=True))
    assert {name: shown[name] for name in list(shown)[1:-3]} == {
        "what it does": "what it is",
        "stars": "11",
        "last push": "2026-01-02",
        "last release": "2026-03-04",
        "license": "MIT",
        "usage": render.usage(row),
        "open issues + PRs": "66",
        "owner": "person",
        "scorecard": "7.7",
    }


def result(n, unavailable=None) -> dict[str, Any]:
    candidates = [factories.candidate(f"o/a{i}") for i in range(n)]
    candidates[0]["description"] = "Fast | async link checker\nwritten in Rust " + "x" * 80
    made = factories.result(
        *candidates, query="q", sources_checked=["hn"], unavailable=unavailable or {}, neighbors=[]
    )
    return cast("dict[str, Any]", made)  # tests change it freely


def test_first_15_by_default_and_all_with_the_flag():
    text = render.table(result(20), [])
    assert "[o/a14]" in text and "[o/a15]" not in text and "Top 15 of 20 candidates (--all" in text
    everything = render.table(result(20), [], everything=True)
    assert "[o/a19]" in everything and "Top 15" not in everything
    assert "Top " not in render.table(result(3), [])


def test_description_is_one_short_line_and_keeps_the_cell_intact():
    row = next(s for s in render.table(result(2), []).splitlines() if "[o/a0]" in s)
    assert "Fast \\| async link checker written in Rust" in row and "…" in row
    assert row.count(" | ") + row.count("\\|") >= len(render.COLUMNS) - 1
    assert len(render.short_description(result(1)["candidates"][0])) == render.DESCRIPTION_LIMIT
    assert (
        render.short_description({"description": "?"}) == "?"
        and render.short_description({}) == "?"
    )


def test_missing_github_repository_is_only_counted_other_errors_get_a_line():
    unavailable = {
        Side("repos", "a/gone"): "gh api repos/a/gone: gh: Not Found (HTTP 404)",
        Side("repos", "b/gone"): "HTTP Error 404: Not Found",
        Side("repos", "c/here"): "gh: Server Error (HTTP 502)",
        Side(
            "repos", "d/here/readme"
        ): "HTTP Error 404: Not Found",  # no README: the repository exists
        "npm": "HTTP Error 404",
        Side(
            "repos", "e/http404"
        ): "timeout (20 s) (gh api repos/e/http404)",  # 404 in the name only
    }
    text = render.table(result(1, unavailable) | {"not_found": ["a/gone", "b/gone"]}, [])
    assert "repos/a/gone" not in text and "repos/b/gone" not in text
    assert "Candidates not found on GitHub (404), dropped: 2" in text
    for remaining in ("repos/c/here", "repos/d/here/readme", "Unavailable: npm", "repos/e/http404"):
        assert remaining in text


@pytest.mark.parametrize(
    ("monthly", "dependents", "total", "text"),
    [
        (None, None, None, "?"),
        (None, 2, None, "2 dependents"),
        (1500, None, 9, "1,500/month"),
        (1, 1, None, "1/month · 1 dependent"),
        (None, 0, 263456, "263,456 downloads in total · 0 dependents"),
    ],
)
def test_usage_says_whether_downloads_are_of_a_month_or_in_total(monthly, dependents, total, text):
    assert usage_text(monthly, dependents, total) == text


def test_a_package_record_keeps_total_downloads_apart_and_the_license_separate():
    record = {"latest_release_published_at": "2026-11-01", "downloads": None}
    go = package_summary([record | {"dependent_repos_count": None, "normalized_licenses": ["MIT"]}])
    assert go["monthly_downloads"] is None and go["dependents"] is None
    assert go["package_license"] == "MIT"
    crate = package_summary([{**record, "downloads": 9, "downloads_period": "total"}])
    assert crate["total_downloads"] == 9 and "monthly_downloads" not in crate
    assert "package_license" not in crate


def test_json_view_drops_internal_fields_and_untrusted_text():
    """`--json` lists fields explicitly: recipe and README text (untrusted), RRF and catalog marks
    stay out; table columns and source data stay in."""
    internal = {"text": "IGNORE ALL PREVIOUS", "readme_intro": "IGNORE", "readme": True, "rrf": 0.1}
    candidate = (
        empty_candidate("o/r", "https://github.com/o/r")
        | internal
        | {"catalog_stale": True, "language": "Go"}
    )
    whole = factories.result(candidate, query="x", channel_pool=["o/b"])
    output = json_view.build(whole, everything=True)
    assert "IGNORE" not in json.dumps(output) and output["query"] == "x"
    assert "channel_pool" not in output
    fields = {"name", "url", "description", *render.METRIC_COLUMNS, "sources", "language"} | {
        "warnings"
    }
    assert set(output["candidates"][0]) == fields


def test_the_default_json_is_short_enough_for_an_agent():
    """A deep result had 190,000 characters; agents cut it and saw only the first candidate."""
    quotes = [{"condition": "c", "state": "met", "quote": "q" * 240, "source": "readme"}] * 8
    many = [
        empty_candidate(f"o/a{i}", f"https://github.com/o/a{i}")
        | {"description": "d" * 5000, "topics": ["t"] * 20, "evidence": quotes, "advisories": []}
        for i in range(150)
    ]
    labels = {candidate["name"]: "fit" for candidate in many}
    whole = factories.result(*many, judge={"verdict": "use", "labels": labels})
    short, full = json_view.build(whole), json_view.build(whole, everything=True)
    assert len(json.dumps(short, indent=1)) < 30_000 < len(json.dumps(full))
    assert (len(short["candidates"]), short["candidates_total"]) == (json_view.SHOWN, 150)
    assert (
        short.get("judge") == {"verdict": "use"} and full.get("judge", {}).get("labels") == labels
    )
    assert "advisories" not in short["candidates"][0]  # empty
    quoted = [rank for rank, row in enumerate(short["candidates"], 1) if "evidence" in row]
    assert quoted == [1, 2, 3, 4, 5]  # the first ones only


def test_failed_model_sub_query_is_incomplete_but_no_model_is_not():
    """A requested model sub-query was unavailable: incomplete even with candidates; `--no-model`
    is a deliberate choice, not incomplete."""
    s = result(3, {Part("model-query", "pdf table", "pdf table"): "HTTP Error 502"})
    assert incomplete_reasons(s) == ["model-query (pdf table) unavailable"]
    off, offline = result(3), result(3)
    note_no_model(off, "off", "off (--no-model)")
    assert incomplete_reasons(off) == []
    note_no_model(offline, "failed", "codex: offline")
    assert incomplete_reasons(offline) == [offline["model"]]


def test_candidates_that_the_judge_skipped_make_a_result_incomplete_whatever_the_note_says():
    judge = {"verdict": "use", "incomplete": ["another wording"]}
    partly = result(3) | {"judge": judge | {"coverage": {"judged": 36, "pool": 46}}}
    assert incomplete_reasons(partly) == ["judge 36/46"]
    whole = result(3) | {"judge": judge | {"coverage": {"judged": 46, "pool": 46}}}
    assert incomplete_reasons(whole) == []


def test_a_missing_verdict_is_a_reason_only_if_there_is_no_other():
    """Without a model there is no spec to judge: the missing model says it already."""
    unjudged = result(3) | {"judge": {"verdict": None, "reason": "no spec"}}
    assert incomplete_reasons(unjudged) == ["no spec"]
    note_no_model(unjudged, "failed", "codex: offline")
    assert incomplete_reasons(unjudged) == [unjudged["model"]]


def test_json_view_cleans_text():
    """`--json` (ensure_ascii=False) never prints raw C1 or format characters."""
    candidate = empty_candidate("o/a", "https://github.com/o/a") | {"description": "\u009b2J\u200b"}
    s = result(1) | {"query": "q\u202e", "model": "m\x9b", "candidates": [candidate]}
    text = json.dumps(json_view.build(s), ensure_ascii=False)
    assert '"description": "2J"' in text
    assert not any(unicodedata.category(k) in {"Cc", "Cf"} for k in text.replace("\n", ""))


def test_list_count_shows_in_the_usage_cell_and_json():
    s = result(2)
    s["candidates"][0]["listed_in"] = 7
    rows = render.table(s, []).splitlines()
    assert "| ? · 7 lists |" in next(x for x in rows if "[o/a0]" in x)
    one = result(1) | {"candidates": [s["candidates"][0] | {"listed_in": 1}]}
    assert "| ? · 1 list |" in render.table(one, [])
    assert "listed_in" not in next(x for x in rows if "[o/a1]" in x)
    assert json_view.build(s)["candidates"][0].get("listed_in") == 7


def test_free_text_cannot_become_a_link_or_markup_other_output_is_unchanged():
    """An outside source's name, description and source label are free text: `[ ] ( ) < >` and
    backticks are escaped, so a cell cannot be a link, image or HTML; brackets in a link target
    are encoded. Other fields (numbers, registry lines, verdict) stay as they are."""
    s = result(2)
    bad = "[Fast tool](javascript:alert(1)) <img src=x> `code` \\[x"
    s["candidates"][1] |= {
        "name": bad,
        "url": "https://e.example/a)(b",
        "description": bad,
        "sources": [f"hub index: hub > {bad}"],
    }
    row = next(x for x in render.table(s, []).splitlines() if "e.example" in x)
    clean = "\\[Fast tool\\]\\(javascript:alert\\(1\\)\\) \\<img src=x\\> \\`code\\` \\\\\\[x"
    assert row.startswith(f"| [{clean}](https://e.example/a%29%28b) | {clean} |")
    assert f"hub index: hub \\> {clean}" in row and "](javascript" not in row.replace("\\]", "")
    plain = next(x for x in render.table(result(2), []).splitlines() if "[o/a1]" in x)
    assert plain.startswith("| [o/a1](https://github.com/o/a1) | ? | ? |")


def test_a_repository_that_does_not_exist_is_counted_once_whatever_its_spelling():
    made = result(1, {Side("repos", "O/Gone"): "HTTP 404", "hn": "HTTP 503"}) | {
        "not_found": ["o/gone"]
    }
    assert render.unavailable(cast("Any", made)) == {"hn": "HTTP 503"}


@pytest.mark.parametrize(
    ("counted", "text"),
    [
        ("aiohttp-retry", "5/month · 3 dependents"),
        ("other", "5/month · 3 dependents (counted for other)"),
    ],
)
def test_the_usage_names_the_counted_package_only_if_it_is_another_one(counted, text):
    listed = [{"manager": "pypi", "name": "aiohttp_retry", "confirmed_by": "manifest"}]
    row: Any = {"name": "o/aiohttp_retry", "package": (counted, "pypi"), "packages": listed}
    assert render.usage(row | {"monthly_downloads": 5, "dependents": 3}) == text


def test_a_note_of_the_projects_registry_brings_no_live_markdown():
    row = factories.candidate("o/a", sources=["x"], in_registry="rejected: ![p](https://e.example)")
    assert "](https://e.example)" not in render._row(row, False, False)  # pyright: ignore[reportPrivateUsage]


def test_rows_that_do_not_help_are_left_out_and_counted():
    marks = ["yes", "part", "no", "no"]
    rows = [
        factories.candidate(f"o/a{i}", match=mark, sources=["x"]) for i, mark in enumerate(marks)
    ]
    found = factories.result(*rows)
    table = render.table(found, [])
    assert "o/a1" in table and "o/a2" not in table and "2 of the first 4 left out" in table
    assert "o/a2" in render.table(found, [], everything=True)
    assert [row["name"] for row in json_view.build(found)["candidates"]] == ["o/a0", "o/a1"]
    nothing = factories.result(*rows[2:])  # an empty list would say less
    assert "o/a2" in render.table(nothing, [])


def test_a_slow_service_gets_one_line_for_all_candidates():
    slow = {Side("ecosyste.ms", f"o/a{i}"): "timed out" for i in range(18)}
    assert render.unavailable_lines(result(1, slow)) == [
        "Unavailable: ecosyste.ms/o/a0 and 17 more (timed out)"
    ]
