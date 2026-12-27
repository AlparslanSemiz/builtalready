"""Outputs pass the strict copy of the published schema (`tests/output_schema.py`): real ones,
trimmed to a few candidates (`tests/data/output`), and the edge cases of the short form."""

import json
from pathlib import Path
from typing import Any

import pytest

from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.result import ModelState
from builtalready.core.view import json_view, render
from builtalready.llm import judge
from tests.output_schema import PUBLISHED, problems

OUTPUTS = Path(__file__).parents[2] / "data" / "output"


def _read(name: str) -> Any:
    return json.loads((OUTPUTS / name).read_text(encoding="utf-8"))


def _form(name: str) -> str:
    """`-all`: `--all`; `in-house`: the list of `--in-house`."""
    house = "in_house" if name.startswith("in-house") else ""
    if name.endswith("-all.json"):
        return f"{house}_all" if house else "all"
    return house


@pytest.mark.parametrize("name", sorted(path.name for path in OUTPUTS.glob("*.json")))
def test_real_outputs_pass_the_strict_schema(name):
    assert problems(_read(name), _form(name)) == []


def test_the_strict_copy_refuses_a_field_that_the_published_schema_allows():
    data = _read("quick.json")
    data["candidates"][0]["internal"] = 1
    assert problems(data) == ["candidates/0: Additional properties are not allowed "
                              "('internal' was unexpected)"]  # fmt: skip
    assert "additionalProperties" not in json.dumps(PUBLISHED["$defs"]["candidate"])


def test_the_short_form_refuses_the_long_lists_of_all():
    for name in ("defaults-all.json", "deep-judged-all.json"):
        found = problems(_read(name))
        assert any(line.startswith(("searches", "judge", "web")) for line in found), name


def test_coverage_counts_cannot_be_negative():
    data = _read("deep-judged-all.json")
    data["judge"]["coverage"]["not_judged"] = -1
    assert problems(data, "all") == ["judge/coverage/not_judged: -1 is less than the minimum of 0"]


def _empty_result() -> dict[str, Any]:
    """A result where every value that the short form may drop is empty."""
    lists = ("sources", "recipes", "topics", "evidence", "advisories", "packages", "images")
    candidate = empty_candidate("o/a", "") | {
        "description": "\u200b\x1b",  # only characters that the cleaning removes
        **dict.fromkeys(("quality_notes", "in_registry", "language", "moved_to"), ""),
        **{field: [] for field in lists},
        **dict.fromkeys(("monthly_downloads", "dependents"), None),
        "archived": False, "awesome": 0, "listed_in": 0,
    }  # fmt: skip
    return {
        "query": "q", "candidates": [candidate], "incomplete": False, "incomplete_reasons": [],
        "sources_checked": [], "unavailable": {}, "not_applicable": {}, "not_found": [],
        "neighbors": [], "registry_matches": [], "model": "", "models": {},
        "judge": {"verdict": None, "reason": "no spec"},
    }  # fmt: skip


def test_empty_values_keep_both_forms_valid():
    result = _empty_result()
    short, everything = json_view.build(result), json_view.build(result, everything=True)
    assert problems(short) == [] and problems(everything, "all") == []
    assert short["candidates"][0]["description"] == "?"  # cleaned first, then `?`
    assert "url" not in short["candidates"][0] and everything["candidates"][0].get("url") == ""


def test_what_a_reader_must_know_stands_before_the_candidates():
    """Coding agents cut a long output; the warnings behind the candidates were lost."""
    result = _empty_result() | {"conditions_checked": False}
    result["not_applicable"] = {"catalog": "no catalog on this machine (x)"}
    for everything in (False, True):
        view = json_view.build(result, everything)
        fields = list(view)
        first = fields[: fields.index("candidates")]
        assert {"incomplete", "incomplete_reasons", "conditions_checked", "hints"} <= set(first)
        assert "builtalready setup" in view.get("hints", ["", ""])[1]
        assert problems(view, "all" if everything else "") == []
    assert "hints" not in json_view.build(_empty_result())


def test_a_weak_list_says_so_before_the_candidates():
    part = [{"name": "o/a", "url": "https://github.com/o/a", "sources": ["x"], "match": "part"}]
    result = _empty_result() | {"candidates": part, "model_state": ModelState("off")}
    del result["judge"]
    first, second = render.hints(result)
    assert "No model took part" in first and "No candidate does the whole job" in second
    part[0]["match"] = "yes"
    assert render.hints(_empty_result() | {"candidates": part}) == []


def test_a_judge_without_a_verdict_passes_in_both_forms():
    data = _read("deep-judged-all.json")
    data.pop("spec")
    judge.evaluate(data)  # a real way to no verdict: there is no spec to judge by
    assert data["judge"] == {"verdict": None, "reason": "no spec"}
    assert problems(json_view.build(data)) == []
    assert problems(json_view.build(data, everything=True), "all") == []


def test_a_forge_home_a_mirror_note_and_unresolved_names_pass_both_forms():
    result = _empty_result()
    result["candidates"][0] |= {
        "name": "x/foot", "url": "https://github.com/x/foot", "home": "https://codeberg.org/dnkl/foot",
        "quality_notes": "unofficial mirror, lives at https://codeberg.org/dnkl/foot "
                         "(its GitHub homepage, not checked)",
    }  # fmt: skip
    result["unverified"] = [{"name": "borgbackup.org", "url": "https://borgbackup.org"}]
    result["unresolved_names"] = ["Cactus Comments", "@biomejs/biome"]
    short, everything = json_view.build(result), json_view.build(result, everything=True)
    assert problems(short) == [] and problems(everything, "all") == []
    assert short.get("unverified", [])[1:] == [{"name": "Cactus Comments", "url": ""},
                                       {"name": "@biomejs/biome", "url": ""}]  # fmt: skip
    assert short["candidates"][0].get("home") == "https://codeberg.org/dnkl/foot"
    result["candidates"][0]["home"] = "javascript:alert(1)"
    assert problems(json_view.build(result))  # the schema takes a plain https address only


def test_a_well_known_archived_tool_behind_the_shown_rows_is_named():
    rows = [empty_candidate(f"o/t{i}", "") | {"stars": 9} for i in range(12)]
    rows[11] |= {"name": "minio/minio", "stars": 61000, "archived": True, "match": "yes"}
    result = _empty_result() | {"candidates": rows}
    assert render.hints(result) == ["Archived, so not among the first: minio/minio (61,000 stars)"]
    result["candidates"][-1] |= {"stars": 2690, "monthly_downloads": 138_003_469}
    assert "(2,690 stars)" in render.archived_line(result)
    rows[11]["match"] = "no"
    assert render.hints(result) == []
