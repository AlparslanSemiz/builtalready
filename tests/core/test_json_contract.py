"""The `--json` contract: the code and docs/json-output.md name the same fields."""

import re
from pathlib import Path

from builtalready.core import candidate_rows
from builtalready.core.need import defaults
from builtalready.core.view import json_view

DOCUMENT = (Path(__file__).parents[2] / "docs" / "json-output.md").read_text(encoding="utf-8")


def _section(title: str) -> set[str]:
    """Field names in the first column of the table under a heading."""
    text = DOCUMENT.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]
    cells = [row.split("|")[1] for row in text.splitlines() if row.startswith("| `")]
    return set(re.findall(r"`(\w+)`", " ".join(cells)))


def test_every_result_field_is_documented_and_nothing_else_is_promised():
    assert _section("Result") == set(json_view.RESULT_FIELDS)


def test_every_candidate_field_is_documented_and_nothing_else_is_promised():
    assert _section("Candidate") == set(json_view.FIELDS)


def test_internal_fields_stay_out_of_the_output():
    candidate = candidate_rows.empty_candidate("o/a", "https://github.com/o/a") | {
        "rrf": 0.1,
        "text": "x",
    }
    view = json_view.build({"query": "q", "candidates": [candidate], "channel_pool": ["o/b"]})
    assert "channel_pool" not in view
    assert not {"rrf", "text"} & set(view["candidates"][0])


def test_the_defaults_field_is_documented():
    view = defaults.view([("project", "/p/builtalready.toml")], {}, {}, judged=False)
    assert _section("Defaults") == set(view)
