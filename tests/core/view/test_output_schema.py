"""The published schema of the `--json` output (`data/schemas/output.json`) says what the code
produces: the same fields as docs/json-output.md, `json_view` and `output_types`, the same kinds of
values and the same enumerations as the code. Real outputs are in `test_output_examples.py`."""

import json
import re
from pathlib import Path
from typing import Any, get_args, get_type_hints, is_typeddict

import pytest

from builtalready.__main__ import main
from builtalready.core import output_types as types
from builtalready.core.install import images, ownership
from builtalready.core.install.registries import REGISTRIES
from builtalready.core.judgment import evidence, judged_order, judging, open_points, proof, services
from builtalready.core.need import defaults, spec_rules
from builtalready.core.view import json_view
from builtalready.infra import json_schema
from tests.output_schema import PUBLISHED, STRICT, schema_kinds, type_kinds

DOCUMENT = (Path(__file__).parents[3] / "docs" / "json-output.md").read_text(encoding="utf-8")
DEFS = PUBLISHED["$defs"]
RESULT = DEFS["result"]["properties"]
PAIRS = [  # TypedDict, its object in the schema, and its name in the docs' table of nested objects
    (types.ResultView, DEFS["result"], ""),
    (types.CandidateView, DEFS["candidate"], ""),
    (types.Evidence, DEFS["evidence"], "evidence"),
    (types.Package, DEFS["package"], "packages"),
    (types.Image, DEFS["image"], "images"),
    (types.Judge, DEFS["judge"], ""),
    (types.Coverage, DEFS["judge"]["properties"]["coverage"], "coverage"),
    (types.Details, DEFS["details"], "details"),
    (types.Defaults, DEFS["defaults"], ""),
    (types.DefaultsFile, DEFS["defaults"]["properties"]["files"]["items"], "files"),
    (types.DefaultsCondition, DEFS["defaults"]["properties"]["conditions"]["items"], "conditions"),
    (types.Unverified, RESULT["unverified"]["items"], "unverified"),
    (types.RegistryMatch, RESULT["registry_matches"]["items"], "registry_matches"),
    (types.Models, RESULT["models"], "models"),
    (types.Searches, RESULT["searches"], "searches"),
    (types.Spec, DEFS["spec"], "spec"),
    (types.FormChoice, DEFS["form"], ""),
    (types.Choice, DEFS["choice"], ""),
    (types.SpecCondition, DEFS["condition"], ""),
    (types.Assumption, RESULT["assumptions"]["items"], "assumptions"),
    (types.Web, DEFS["web"], "web"),
    (types.WebCandidate, DEFS["web"]["properties"]["candidates"]["items"], ""),
]


def _enum(schema: dict[str, Any]) -> set[Any]:
    return set(schema["enum"]) - {None}


def _section(title: str) -> set[str]:
    """Field names in the first column of the table under a heading."""
    text = DOCUMENT.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]
    cells = [row.split("|")[1] for row in text.splitlines() if row.startswith("| `")]
    return set(re.findall(r"`(\w+)`", " ".join(cells)))


def _nested() -> dict[str, set[str]]:
    """The docs' table of nested objects: object name → the fields named in its row."""
    text = DOCUMENT.split("## Nested objects\n", 1)[1].split("\n## ", 1)[0]
    rows = [row.split("|")[1:3] for row in text.splitlines() if row.startswith("| `")]
    return {name.strip(" `"): set(re.findall(r"`(\w+)`", fields)) for name, fields in rows}


def test_documented_fields_are_the_schema_and_the_code():
    candidate, judge = DEFS["candidate"]["properties"], DEFS["judge"]["properties"]
    assert _section("Result") == set(RESULT) == set(json_view.RESULT_FIELDS)
    assert _section("Candidate") == set(candidate) == set(json_view.FIELDS)
    assert _section("Judge") == set(judge)
    assert _section("Defaults") == set(DEFS["defaults"]["properties"])
    documented = {name: schema for _, schema, name in PAIRS if name}
    assert _nested() == {name: set(schema["properties"]) for name, schema in documented.items()}


def test_the_defaults_field_of_the_code_is_documented():
    view = defaults.view([("project", "/p/builtalready.toml")], {}, {}, judged=False)
    assert _section("Defaults") == set(view)


@pytest.mark.parametrize("typed, schema, _", PAIRS, ids=lambda item: getattr(item, "__name__", ""))
def test_typed_dicts_have_the_fields_kinds_and_required_fields_of_the_schema(typed, schema, _):
    assert is_typeddict(typed)
    hints = get_type_hints(typed)
    assert set(hints) == set(schema["properties"])
    assert typed.__required_keys__ == set(schema.get("required", []))
    for field, annotation in hints.items():
        assert type_kinds(annotation) == schema_kinds(schema["properties"][field]), field


def test_every_enumeration_is_the_set_of_the_code():
    candidate, package, image = DEFS["candidate"]["properties"], DEFS["package"], DEFS["image"]
    labels = {label for label in judged_order.RANK if label}
    assert set(get_args(types.Verdict)) | {None} == set(
        DEFS["judge"]["properties"]["verdict"]["enum"]
    )
    assert set(get_args(types.Label)) == labels
    judged = re.fullmatch(r"\^\((.*)\)\( .*\)\?: ", candidate["judge"]["pattern"])
    assert judged and set(judged.group(1).split("|")) == labels
    states = {"met", "violated", evidence.SUSPECT, evidence.CONFLICT}
    assert set(types.EVIDENCE_STATES) == set(get_args(types.EvidenceState)) == states
    assert set(get_args(types.EvidenceSource)) == {
        *proof.SOURCES.values(),
        "package registry",
        "its manifest",
        services.COMPOSE,
        "github",
    }
    assert set(get_args(types.PackageProof)) == set(ownership.PROOF)
    assert set(get_args(types.Manager)) == _managers() == _enum(package["properties"]["manager"])
    assert set(get_args(types.ImageProof)) == set(images.WORDING)
    assert set(get_args(types.StatedIn)) == set(images.STATED_WORDING)
    assert _enum(image["properties"]["stated_in"]) == set(images.STATED_WORDING)


def test_every_enumeration_of_the_conditions_is_the_set_of_the_code():
    spec, registry = json_schema.read("spec"), json_schema.read("registry")
    assert set(get_args(types.ConditionKind)) == set(spec_rules.LISTS)
    assert set(get_args(types.AssumptionField)) == set(spec_rules.LABEL)
    status = registry["properties"]["tools"]["items"]["properties"]["status"]
    assert set(get_args(types.RegistryStatus)) == set(status["enum"])
    assert set(get_args(types.Form)) == set(
        spec["properties"]["form"]["properties"]["value"]["enum"]
    )
    assert set(get_args(types.Form)) == set(spec_rules.FORMS)
    assert set(get_args(types.Origin)) == set(spec["$defs"]["origin"]["enum"])


def _managers() -> set[str]:
    """Every ecosystem a package can come from: the registries and Homebrew."""
    return {*REGISTRIES, *ownership.HOMEBREW}


def test_the_short_form_has_the_limits_of_the_code():
    candidates = PUBLISHED["properties"]["candidates"]
    topics, evidence_ = candidates["allOf"]
    assert candidates["maxItems"] == json_view.SHOWN
    assert topics["items"]["properties"]["topics"]["maxItems"] == json_view.TOPICS
    assert len(evidence_["prefixItems"]) == json_view.PROVEN
    short = PUBLISHED["properties"].items()
    long_only = {field: set(schema.get("properties", ())) for field, schema in short}
    assert long_only == {"candidates": set()} | {
        field: set(lists) for field, lists in json_view.LONG_LISTS.items()
    }


def test_the_version_is_the_last_part_of_the_id_and_the_command_prints_the_schema(capsys):
    assert STRICT["$id"].rsplit("/", 1)[1] == str(json_view.SCHEMA_VERSION)
    assert RESULT["schema_version"]["const"] == json_view.SCHEMA_VERSION
    main(["schema"])
    assert json.loads(capsys.readouterr().out) == PUBLISHED


def test_every_row_note_of_the_judge_fits_the_schema():
    pattern = DEFS["candidate"]["properties"]["judge"]["pattern"]
    spec = spec_rules.from_input({"job": "lint", "must_not": ["requires Kubernetes"]})
    conditions = [
        judging.job_condition(spec, "x", False),
        *spec_rules.conditions(spec),
        {"kind": "must", "text": "shares (all) lists", "origin": "assumed"},
    ]
    states = dict.fromkeys(range(1, len(conditions) + 1), "unknown") | {1: "met"}
    for label in get_args(types.Label):
        note = open_points.row_note(label, conditions, states, "why: x")
        assert "Kubernetes" in note and "assumed, not proven: shares" in note
        assert re.match(pattern, note) and re.match(pattern, f"{label}: why")
