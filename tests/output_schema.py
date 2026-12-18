"""The strict copy of the published output schema (`data/schemas/output.json`), for the project's
own tests: every listed object allows no other field, so an undocumented field cannot slip into
the output. The published schema allows them: adding a field is compatible."""

from types import UnionType
from typing import Any, Literal, Union, get_args, get_origin, is_typeddict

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


def resolve(node: dict[str, Any]) -> dict[str, Any]:
    """A schema node with its local `$ref` (`#/$defs/<name>`) followed."""
    while "$ref" in node:
        node = PUBLISHED["$defs"][node["$ref"].removeprefix("#/$defs/")] | {
            key: value for key, value in node.items() if key not in ("$ref", "description")
        }
    return node


def schema_kinds(node: dict[str, Any]) -> frozenset[Any]:
    """What a schema node allows, as plain kinds: JSON types, `("=", value)` for a constant or an
    enumeration, `("array", <kinds of an item>)` for a list."""
    node = resolve(node)
    if "anyOf" in node:
        return frozenset().union(*(schema_kinds(part) for part in node["anyOf"]))
    if "const" in node:
        return frozenset({("=", node["const"])})
    if "enum" in node:
        return frozenset("null" if value is None else ("=", value) for value in node["enum"])
    kinds = node["type"] if isinstance(node["type"], list) else [node["type"]]
    return frozenset(
        ("array", schema_kinds(node["items"])) if kind == "array" else kind for kind in kinds
    )


def type_kinds(annotation: Any) -> frozenset[Any]:
    """The same kinds for a type annotation of `output_types` (a TypedDict or dict is "object")."""
    origin, arguments = get_origin(annotation), get_args(annotation)
    simple = {str: "string", int: "integer", bool: "boolean", type(None): "null"}
    if annotation in simple:
        return frozenset({simple[annotation]})
    if origin is Literal:
        return frozenset(("=", value) for value in arguments)
    if origin in (Union, UnionType):
        return frozenset().union(*(type_kinds(argument) for argument in arguments))
    if origin is list:
        return frozenset({("array", type_kinds(arguments[0]))})
    if origin is dict or is_typeddict(annotation):
        return frozenset({"object"})
    raise TypeError(f"no JSON kind for {annotation!r}")
