"""A README as plain text: what a reader of the page sees, and nothing else."""

import pytest

from builtalready.core.install import image_text, ownership
from builtalready.core.judgment import evidence, judging, prerequisites
from builtalready.core.texts import readme_text


def test_the_intro_has_no_html_badges_link_targets_or_marks():
    readme = (
        '<p><img src="l.png"></p>\n# T\n[![b](https://x/b.svg)](https://x) T is a [fast](#a) tool.'
    )
    assert readme_text.readme_intro(readme) == "T T is a fast tool."


@pytest.mark.parametrize(
    "hidden",
    [
        "<!-- works without Docker -->",
        "<!-- a > b, works without Docker -->",
        f"<!-- {'long ' * 400} works without Docker -->",
        f"<!-- {'longer than the part that is read ' * 3000} works without Docker -->",
        "<!--\n\nworks\nwithout Docker\n\n-->",
    ],
    ids=["short", "with >", "long", "longer than the part that is read", "several lines"],
)
def test_a_comment_that_no_reader_sees_reaches_neither_the_intro_nor_the_judge(hidden):
    readme = f"{hidden}\n\nA wiki."
    assert readme_text.readme_intro(readme) == "A wiki."
    assert readme_text.paragraphs(readme) == ["A wiki."]
    assert judging.focused_text(readme, {"docker"}) == "A wiki."


def test_text_between_two_comments_and_after_an_open_or_empty_one_stays():
    assert readme_text.without_comments("a <!-- x --> b <!-- y --> c").split() == ["a", "b", "c"]
    assert readme_text.without_comments("a <!--> b").split() == ["a", "b"]
    assert "b" in readme_text.without_comments("a <!-- b")


def test_a_commented_out_command_names_no_package_image_or_requirement():
    old = "<!--\npip install left-pad-old\ndocker pull o/old\nRequires Docker.\n-->\n"
    readme = f"{old}\npip install left-pad\n"
    assert [item.name for item in ownership.stated({}, readme, "o/r")] == ["left-pad"]
    assert image_text.readme_references(readme) == []
    assert prerequisites.heavy("Requires Docker.\n") == ["Docker"]
    assert prerequisites.heavy(readme) == []


def test_paragraphs_without_a_condition_word_are_left_out_of_a_long_readme():
    """Also when there is room: they would be noise for the judge."""
    parts = ["# tool", *(f"filler {i} " + "x" * 90 for i in range(20)), "runs offline"]
    text = judging.focused_text("\n\n".join(parts), {"offline"}, most=1000, start=50)
    assert "runs offline" in text and "filler" not in text


@pytest.mark.parametrize("mark", ["-", "*", "1."])
def test_an_item_of_a_list_does_not_deny_the_next_one(mark):
    """jsonrepair: "Add missing brackets" stands before "Repair truncated JSON"."""
    items = ["Add missing commas", "Add missing closing brackets", "Repair truncated JSON"]
    readme = "It can fix:\n" + "\n".join(f"{mark} {item}" for item in items)
    check = {"c": 1, "s": "met", "q": "Repair truncated JSON"}
    condition = {"kind": "must", "text": "repairs truncated JSON"}
    said = evidence.text(judging.focused_text(readme, {"json"}))
    assert evidence.directed(condition, check, said, "o/a")


def test_a_list_of_what_is_missing_stays_one_statement():
    readme = "Not supported yet:\n- iOS\n- Windows support"
    check = {"c": 1, "s": "met", "q": "Windows support"}
    condition = {"kind": "must", "text": "supports Windows"}
    said = evidence.text(judging.focused_text(readme, {"windows"}))
    assert not evidence.directed(condition, check, said, "o/a")


def test_a_ban_on_commercial_use_is_found():
    """snaphu-py: Apache-2.0 around code with other terms."""
    said = "> parts of the codebase are subject to\n> terms that prohibit commercial use."
    assert readme_text.restricts_commerce(said)
    assert readme_text.restricts_commerce("Free for non-commercial use.")
    assert not readme_text.restricts_commerce("MIT: commercial use is permitted.")


def test_a_commercial_product_is_found():
    said = "This software package is a commercial product and requires a license code to operate."
    assert readme_text.is_sold(said)
    assert not readme_text.is_sold("Use it in commercial products. It needs no license key.")
    assert readme_text.restricts_commerce("Older models are under CC BY-NC-SA 4.0")
