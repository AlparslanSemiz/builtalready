"""`builtalready schema`: print the JSON Schema of what `--json` prints (docs/json-output.md)."""

import argparse
import json
from collections.abc import Sequence

from builtalready.infra import json_schema


def main(argv: Sequence[str]) -> None:
    """Print `data/schemas/output.json`."""
    argparse.ArgumentParser(
        prog="builtalready schema",
        description="Print the JSON Schema (draft 2020-12) of the --json output.",
    ).parse_args(argv)
    print(json.dumps(json_schema.read("output"), ensure_ascii=False, indent=2))
