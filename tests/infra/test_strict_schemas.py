"""The schemas that go to the models follow Codex's strict output format (no network, no model)."""

import pytest

from builtalready.infra import json_schema


@pytest.mark.parametrize("name", ["suggestion", "spec", "judge", "web", "relevance"])
def test_schemas_sent_to_the_model_follow_codexs_strict_format(name):
    """Codex `--output-schema` is strict (a real run returned HTTP 400): no other key next to
    `$ref`, every property of an object is required, and extra properties are closed. With a
    schema that does not follow this, the family fails on every question and that looks like a
    usage limit."""

    def defects(node, path=""):
        if isinstance(node, list):
            return [k for i, d in enumerate(node) for k in defects(d, f"{path}/{i}")]
        if not isinstance(node, dict):
            return []
        found = [f"{path}: key next to $ref"] if "$ref" in node and len(node) > 1 else []
        if "properties" in node:
            missing = set(node["properties"]) - set(node.get("required", []))
            found += [f"{path}: not required {sorted(missing)}"] if missing else []
            off = node.get("additionalProperties") is False
            found += [] if off else [f"{path}: extra properties are open"]
        return found + [k for a, d in node.items() for k in defects(d, f"{path}/{a}")]

    assert defects(json_schema.read(name)) == []
