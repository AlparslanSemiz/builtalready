"""The strict copy of the published output schema (`data/schemas/output.json`), for the project's
own tests: every listed object allows no other field, so an undocumented field cannot slip into
the output. The published schema allows them: adding a field is compatible."""

from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from builtalready.infra import json_schema

PUBLISHED = json_schema.read("output")


def strict(node: Any) -> Any:
    """The schema with `additionalProperties: false` on every object that lists its fields and
    says nothing else about other fields (maps such as `unavailable` keep their rule)."""
    if isinstance(node, list):
        return [strict(item) for item in node]
    if not isinstance(node, dict):
        return node
    tight = {key: strict(value) for key, value in node.items()}
    if tight.get("type") == "object" and "properties" in tight:
        tight.setdefault("additionalProperties", False)
    return tight


STRICT = strict(PUBLISHED)
_REGISTRY = Registry().with_resource(STRICT["$id"], Resource.from_contents(STRICT))


def problems(data: Any, form: str = "") -> list[str]:
    """What breaks the strict schema: `form` is "" (the result as printed by default), "all"
    (`--all`) or "in_house" (`--in-house`, a list)."""
    target = f"{STRICT['$id']}#/$defs/{form}" if form else STRICT["$id"]
    validator = Draft202012Validator({"$ref": target}, registry=_REGISTRY)
    return sorted(
        f"{'/'.join(map(str, error.absolute_path)) or '.'}: {error.message}"
        for error in validator.iter_errors(data)
    )
