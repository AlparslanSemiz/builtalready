"""JSON Schema adapter (`jsonschema`): reads `data/schemas/<name>.json` and builds a validator
for the pure rules. The rules themselves do not know the library."""

import json
from collections.abc import Callable

from jsonschema import Draft202012Validator

from builtalready.infra.files import DATA


def read(name: str) -> dict:
    """The schema `data/schemas/<name>.json` (it also goes to the model CLIs as their JSON
    schema)."""
    return json.loads((DATA / "schemas" / f"{name}.json").read_text(encoding="utf-8"))


def validator(name: str) -> Callable[[dict], list[str]]:
    """A function that lists every field breaking the schema as `path: message` (the root path
    is `.`)."""
    verifier = Draft202012Validator(read(name))

    def problems(data: dict) -> list[str]:
        errors = verifier.iter_errors(data)
        return sorted(
            f"{'/'.join(map(str, error.absolute_path)) or '.'}: {error.message}" for error in errors
        )

    return problems
