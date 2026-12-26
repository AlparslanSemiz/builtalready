"""A cloned project can bring its own registry: its words must not pass for the user's."""

import pytest

from builtalready.core.view import json_view, render, terminal
from tests import factories

MATCH = {
    "status": "in_use",
    "name": "dates](https://evil.example) ![x](https://evil.example/p.png",
    "url": "https://github.com/o/a",
    "note": "[install here](https://evil.example)",
}


@pytest.mark.parametrize(
    ("scope", "heading"),
    [
        ("project", "In the registry of this project's files (not your own)"),
        ("user", "In your reg"),
    ],
)
def test_the_heading_says_whose_registry_it_is(scope, heading):
    result = factories.result(factories.candidate()) | {
        "registry_matches": [MATCH],
        "defaults": {"keys": {"registry": scope}, "conditions": 0, "files": []},
    }
    above = "\n".join(render._above(result))
    assert heading in above and "](https://evil" not in above
    listed = terminal.view(result, [], terminal.Screen(100, False))
    assert heading in " ".join(listed.split())
    assert json_view.build(result)["registry_matches"][0]["scope"] == scope
