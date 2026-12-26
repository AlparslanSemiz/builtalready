"""A model that the user routes elsewhere is not asked past that route."""

import pytest

from builtalready.llm import limits, routes, routing


@pytest.fixture(autouse=True)
def _no_routes(monkeypatch):
    for names in routes.ROUTES.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("family", "variable", "asked"),
    [
        ("claude", "ANTHROPIC_BASE_URL=https://llm.company.example", False),
        ("claude", "ANTHROPIC_BASE_URL=https://api.anthropic.com/", True),
        ("claude", "CLAUDE_CODE_USE_BEDROCK=1", False),
        ("claude", "CLAUDE_CODE_USE_BEDROCK=0", True),
        ("codex", "OPENAI_BASE_URL=https://llm.company.example", False),
        ("codex", "ANTHROPIC_BASE_URL=https://llm.company.example", True),
    ],
)
def test_a_family_with_a_route_of_its_own_is_skipped(monkeypatch, family, variable, asked):
    name, value = variable.split("=")
    monkeypatch.setenv(name, value)
    note, _ = limits.claim(family)
    assert (note is None) == asked
    assert asked or name in str(note)


def test_every_family_says_with_which_variables_it_is_routed():
    assert set(routes.ROUTES) == set(routing.BINARIES)
