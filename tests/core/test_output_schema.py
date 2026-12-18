"""The published schema of the `--json` output (`data/schemas/output.json`) says what the code
produces: the same fields as the documentation, `json_view` and `output_types`, the same values as
the code, and real outputs pass its strict copy (`tests/output_schema.py`)."""

import json
import re
from pathlib import Path
from typing import Any, get_args, is_typeddict

import pytest

from builtalready.__main__ import main
from builtalready.core import evidence, images, json_view, judging, ownership, proof, spec_rules
from builtalready.core import output_types as types
from builtalready.infra import json_schema
from builtalready.sources import ecosystems
from tests.core.test_json_contract import _section
from tests.output_schema import PUBLISHED, STRICT, problems

DEFS = PUBLISHED["$defs"]
OUTPUTS = Path(__file__).parents[1] / "data" / "output"  # real outputs, trimmed to a few candidates
PAIRS = [  # TypedDict and its object in the schema
    (types.ResultView, PUBLISHED),
    (types.CandidateView, DEFS["candidate"]),
    (types.Evidence, DEFS["evidence"]),
    (types.Package, DEFS["package"]),
    (types.Image, DEFS["image"]),
    (types.Judge, DEFS["judge"]),
    (types.Coverage, DEFS["judge"]["properties"]["coverage"]),
    (types.Details, DEFS["details"]),
    (types.Defaults, DEFS["defaults"]),
    (types.DefaultsFile, DEFS["defaults"]["properties"]["files"]["items"]),
    (types.DefaultsCondition, DEFS["defaults"]["properties"]["conditions"]["items"]),
]


def _enum(schema: dict[str, Any]) -> set[Any]:
    return set(schema["enum"]) - {None}


def test_documented_fields_are_the_schema_and_the_code():
    candidate, judge = DEFS["candidate"]["properties"], DEFS["judge"]["properties"]
    assert _section("Result") == set(PUBLISHED["properties"]) == set(json_view.RESULT_FIELDS)
    assert _section("Candidate") == set(candidate) == set(json_view.FIELDS)
    assert _section("Judge") == set(judge)
    assert _section("Defaults") == set(DEFS["defaults"]["properties"])


@pytest.mark.parametrize("typed, schema", PAIRS, ids=lambda item: getattr(item, "__name__", ""))
def test_typed_dicts_have_the_fields_and_required_fields_of_the_schema(typed, schema):
    assert is_typeddict(typed)
    assert set(typed.__annotations__) == set(schema["properties"])
    assert typed.__required_keys__ == set(schema.get("required", []))


def test_every_enumeration_is_the_set_of_the_code():
    candidate, package, image = DEFS["candidate"]["properties"], DEFS["package"], DEFS["image"]
    labels = {label for label in judging.RANK if label}
    assert _enum(DEFS["judge"]["properties"]["verdict"]) == set(get_args(types.Verdict))
    assert _enum(DEFS["label"]) == set(get_args(types.Label)) == labels
    judged = re.fullmatch(r"\^\((.*)\): ", candidate["judge"]["pattern"])
    assert judged and set(judged.group(1).split("|")) == labels
    assert _enum(candidate["match"]) == set(get_args(types.Match))
    states = {"met", "violated", evidence.SUSPECT, evidence.CONFLICT}
    assert _enum(DEFS["evidence"]["properties"]["state"]) == set(types.EVIDENCE_STATES) == states
    assert set(get_args(types.EvidenceState)) == states
    sources = {*proof.SOURCES.values(), "github"}
    assert _enum(DEFS["evidence"]["properties"]["source"]) == sources
    assert set(get_args(types.EvidenceSource)) == sources
    proofs = _enum(package["properties"]["confirmed_by"])
    assert proofs == set(get_args(types.PackageProof)) == set(ownership.PROOF)
    assert _enum(package["properties"]["manager"]) == _managers()
    assert _enum(image["properties"]["confirmed_by"]) == set(images.WORDING)
    assert set(get_args(types.ImageProof)) == set(images.WORDING)
    stated = _enum(image["properties"]["stated_in"])
    assert stated == set(get_args(types.StatedIn)) == set(images.STATED_WORDING)


def test_every_enumeration_of_the_conditions_is_the_set_of_the_code():
    spec, registry = json_schema.read("spec"), json_schema.read("registry")
    defaults = DEFS["defaults"]["properties"]
    assert _enum(DEFS["scope"]) == set(get_args(types.Scope))
    kinds = _enum(defaults["conditions"]["items"]["properties"]["kind"])
    assert kinds == set(get_args(types.ConditionKind)) == set(spec_rules.LISTS)
    assumed = PUBLISHED["properties"]["assumptions"]["items"]["properties"]["field"]
    assert _enum(assumed) == set(spec_rules.LABEL)
    status = registry["properties"]["tools"]["items"]["properties"]["status"]
    assert _enum(DEFS["registry_status"]) == set(status["enum"])
    form = DEFS["spec"]["properties"]["form"]["allOf"][1]["properties"]["value"]
    assert _enum(form) == set(spec["properties"]["form"]["properties"]["value"]["enum"])
    assert _enum(DEFS["origin"]) == set(spec["$defs"]["origin"]["enum"])


def _managers() -> set[str]:
    """Every ecosystem a package can come from: manifests, README commands, dependency lines and
    registry pages, the language of the repository, Homebrew."""
    found = {*ownership.MANIFESTS.values(), *ownership.HOMEBREW, *ecosystems.SYSTEMS.values()}
    stated = (*ownership.COMMANDS, *ownership.DECLARED, *ownership.PAGES)
    return found | {ecosystem for ecosystem, _ in stated}


def test_the_strict_copy_refuses_a_field_that_the_published_schema_allows():
    data = json.loads((OUTPUTS / "quick.json").read_text(encoding="utf-8"))
    data["candidates"][0]["internal"] = 1
    assert problems(data) == ["candidates/0: Additional properties are not allowed "
                              "('internal' was unexpected)"]  # fmt: skip
    assert "additionalProperties" not in json.dumps(PUBLISHED["$defs"]["candidate"])


@pytest.mark.parametrize("name", sorted(path.name for path in OUTPUTS.glob("*.json")))
def test_real_outputs_pass_the_strict_schema(name):
    data = json.loads((OUTPUTS / name).read_text(encoding="utf-8"))
    form = "all" if name.endswith("-all.json") else "in_house" if name == "in-house.json" else ""
    assert problems(data, form) == []


def test_the_version_is_the_last_part_of_the_id_and_the_command_prints_the_schema(capsys):
    assert STRICT["$id"].rsplit("/", 1)[1] == str(json_view.SCHEMA_VERSION)
    assert PUBLISHED["properties"]["schema_version"]["const"] == json_view.SCHEMA_VERSION
    main(["schema"])
    assert json.loads(capsys.readouterr().out) == PUBLISHED
