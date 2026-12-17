"""Result table (pure): the first 15 candidates by default, short descriptions, repositories
missing on GitHub only as a count."""

import json
import unicodedata

from builtalready.core import render
from builtalready.core.parsing import METRICS, empty_candidate, package_summary


def result(n, unavailable=None):
    candidates = [empty_candidate(f"o/a{i}", f"https://github.com/o/a{i}") for i in range(n)]
    candidates[0]["description"] = "Fast | async link checker\nwritten in Rust " + "x" * 80
    return {
        "query": "q",
        "registry_matches": [],
        "candidates": candidates,
        "sources_checked": ["hn"],
        "unavailable": unavailable or {},
        "neighbors": [],
        "model": "",
    }


def test_first_15_by_default_and_all_with_the_flag():
    text = render.table(result(20), [])
    assert "[o/a14]" in text and "[o/a15]" not in text and "Top 15 / 20 candidates" in text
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
        "repos/a/gone": "gh api repos/a/gone: gh: Not Found (HTTP 404)",
        "repos/b/gone": "HTTP Error 404: Not Found",
        "repos/c/here": "gh: Server Error (HTTP 502)",
        "repos/d/here/readme": "HTTP Error 404: Not Found",  # no README: the repository exists
        "npm": "HTTP Error 404",
        "repos/e/http404": "timeout (20 s) (gh api repos/e/http404)",  # 404 in the name only
    }
    text = render.table(result(1, unavailable) | {"not_found": ["a/gone", "b/gone"]}, [])
    assert "repos/a/gone" not in text and "repos/b/gone" not in text
    assert "Candidates not found on GitHub (404), dropped: 2" in text
    for remaining in ("repos/c/here", "repos/d/here/readme", "Unavailable: npm", "repos/e/http404"):
        assert remaining in text


def test_package_record_unknown_usage_is_a_question_mark_and_license_is_separate():
    record = {"latest_release_published_at": "2026-11-01", "downloads": None}
    go = package_summary([record | {"dependent_repos_count": None, "normalized_licenses": ["MIT"]}])
    assert go["usage"] == "?" and go["monthly_downloads"] is None and go["dependents"] is None
    assert go["package_license"] == "MIT"
    half = package_summary(
        [{"latest_release_published_at": None, "downloads": None, "dependent_repos_count": 2}]
    )
    assert half["usage"] == "?/month · 2 dependents" and "package_license" not in half


def test_json_view_drops_internal_fields_and_untrusted_text():
    """`--json` lists fields explicitly: recipe and README text (untrusted), RRF and catalog marks
    stay out; table columns and source data stay in."""
    internal = {"text": "IGNORE ALL PREVIOUS", "readme_intro": "IGNORE", "readme": True, "rrf": 0.1}
    candidate = (
        empty_candidate("o/r", "https://github.com/o/r")
        | internal
        | {"catalog_stale": True, "language": "Go"}
    )
    output = render.json_view({"query": "x", "candidates": [candidate]})
    assert "IGNORE" not in json.dumps(output) and output["query"] == "x"
    assert set(output["candidates"][0]) == {"name", "url", *METRICS, "sources", "language"}


def test_failed_model_sub_query_is_incomplete_but_no_model_is_not():
    """A requested model sub-query was unavailable: incomplete even with candidates; `--no-model`
    is a deliberate choice, not incomplete."""
    s = result(3, {"model-query (pdf table)": "HTTP Error 502"})
    assert render.incomplete_reasons(s) == ["model-query (pdf table) unavailable"]
    off = result(3) | {"model": "model unavailable: off (--no-model)"}
    assert render.incomplete_reasons(off) == []


def test_json_view_cleans_text():
    """`--json` (ensure_ascii=False) never prints raw C1 or format characters."""
    candidate = empty_candidate("o/a", "https://github.com/o/a") | {"description": "\u009b2J\u200b"}
    s = result(1) | {"query": "q\u202e", "model": "m\x9b", "candidates": [candidate]}
    text = json.dumps(render.json_view(s), ensure_ascii=False)
    assert '"description": "2J"' in text
    assert not any(unicodedata.category(k) in {"Cc", "Cf"} for k in text.replace("\n", ""))


def test_list_count_shows_in_the_usage_cell_and_json():
    s = result(2)
    s["candidates"][0]["listed_in"] = 7
    rows = render.table(s, []).splitlines()
    assert "| ? · 7 lists |" in next(x for x in rows if "[o/a0]" in x)
    assert "listed_in" not in next(x for x in rows if "[o/a1]" in x)
    assert render.json_view(s)["candidates"][0]["listed_in"] == 7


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
