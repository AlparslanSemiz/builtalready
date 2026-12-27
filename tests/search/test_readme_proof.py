"""What the READMEs of the tools that do the job say about the thing in the need."""

from builtalready.core.view import brief
from builtalready.search import readme_proof
from tests.factories import candidate

NEED = "accessible date range picker"
READMES = {"o/kit": "Buttons and menus.", "o/dates": "An accessible date range picker."}


def _rows(monkeypatch, *names):
    monkeypatch.setattr(readme_proof.package_claims, "readme_of", lambda name: READMES[name])
    return [candidate(name, match="yes", stars=900, description="UI kit") for name in names]


def test_the_first_tool_quotes_its_readme_or_says_what_is_not_named(monkeypatch):
    kit, dates = _rows(monkeypatch, "o/kit", "o/dates")
    readme_proof.add({"candidates": [kit, dates]}, NEED)
    found = brief.start({"candidates": [kit, dates]})
    assert found and found["check"][0].endswith("names: accessible, date, range, picker")
    found = brief.start({"candidates": [dates, kit]})
    assert found and 'its README says: "An accessible date range picker."' in found["why"]


def test_no_note_if_no_tool_uses_the_words_of_the_need(monkeypatch):
    (kit,) = _rows(monkeypatch, "o/kit")
    readme_proof.add({"candidates": [kit]}, NEED)
    assert "not_named" not in kit
