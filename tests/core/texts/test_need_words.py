"""The README line that names the thing in the need, or the words that no text of the tool has."""

import pytest

from builtalready.core.texts import need_words

NEED = "accessible date range picker for Vue 3"


@pytest.mark.parametrize(
    ("about", "readme", "line", "missing"),
    [
        ("a/kit A date range picker", "", "", []),
        (
            "a/kit UI kit",
            "# Kit\n\n- **Date range picker** with [docs](x)",
            "Date range picker with docs",
            [],
        ),
        (
            "a/kit UI kit",
            "# Kit\n\nButtons and menus.",
            "",
            ["date", "range", "picker"],
        ),
        (
            "a/kit UI kit",
            "<!-- a date range picker --> Buttons.",
            "",
            ["date", "range", "picker"],
        ),
    ],
)
def test_the_line_or_the_missing_words(about, readme, line, missing):
    assert need_words.find(NEED, about, readme) == (line, missing)


def test_conditions_and_general_words_do_not_name_the_thing():
    need = "simple library to resize images, without native dependencies"
    assert need_words.words(need) == ["resize", "images"]


def test_the_words_of_a_side_clause_do_not_name_the_thing():
    need = "cookie consent banner that blocks analytics until the visitor agrees"
    assert need_words.words(need) == ["cookie", "consent", "banner"]
