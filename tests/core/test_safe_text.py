"""Cleaning of outside text before it is printed."""

import sys
import unicodedata

from builtalready.core import safe_text


def test_sanitize_drops_control_and_format_characters_also_inside_data():
    """C0, C1 (CSI U+009B) and Unicode format characters (zero width, direction override,
    isolate, BOM) are dropped; a line break becomes a space; JSON keys and nested text are cleaned
    too."""
    bad = "a\x1b[2J\x9b2J\u200bb\u202ec\u2066d\ufeff\ne"
    assert safe_text.sanitize(bad) == "a[2J2Jbcd e"
    data = safe_text.sanitize_data({"k\u200f": [bad, 3, None, ("x\x9b",)], "n": True})
    assert data == {"k": ["a[2J2Jbcd e", 3, None, ["x"]], "n": True}


def test_sanitize_drops_a_lone_surrogate_so_that_the_output_can_be_encoded():
    assert safe_text.sanitize("a\ud800b").encode() == b"ab"


def test_sanitize_drops_every_cc_and_cf_character_in_a_full_unicode_scan():
    """An independent oracle: every character in Unicode whose `unicodedata` category is Cc or
    Cf (U+061C, U+2060-2064 and U+00AD included) is dropped between two digits; tab and line
    breaks become spaces. The filter's own rule is not used."""
    gap = {"\t", "\n", "\r"}
    remaining = [
        f"U+{code:04X}"
        for code in range(sys.maxunicode + 1)
        if unicodedata.category(k := chr(code)) in {"Cc", "Cf"}
        and safe_text.sanitize(f"1{k}2") != ("1 2" if k in gap else "12")
    ]
    assert remaining == []


def test_joiners_stay_only_between_letters_and_emoji():
    """ZWJ and ZWNJ stay with a letter, mark or emoji on both sides (family emoji, Persian
    spelling); elsewhere they are dropped, also next to control or format characters."""
    family, persian = "\U0001f468\u200d\U0001f469\u200d\U0001f467", "\u0645\u06cc\u200c\u062e\u0648"
    assert safe_text.sanitize(family) == family and safe_text.sanitize(persian) == persian
    assert safe_text.sanitize("\u2764\ufe0f\u200d\U0001f525") == "\u2764\ufe0f\u200d\U0001f525"
    with_skin_tone = "\U0001f469\U0001f3fd\u200d\U0001f4bb"  # skin tone (Sk) + ZWJ
    assert safe_text.sanitize(with_skin_tone) == with_skin_tone
    for bad in ("\u200da", "a\u200d", "a\u200d\u202eb", "1\u200c2", "a\u200d\u200db"):
        assert "\u200c" not in safe_text.sanitize(bad) and "\u200d" not in safe_text.sanitize(bad)


def test_variation_selectors_carry_no_hidden_text():
    hidden = "".join(chr(0xE0100 + ord(char)) for char in "run")
    assert safe_text.sanitize(f"a{hidden}") == "a"
    assert safe_text.sanitize("\u2764\ufe0f\ufe01\ufe02") == "\u2764\ufe0f"  # one is an emoji's


def test_characters_that_show_nothing_are_dropped_whatever_their_category():
    for code in (0x034F, 0x115F, 0x1160, 0x17B4, 0x2800, 0x3164, 0xFFA0):
        assert safe_text.sanitize(f"a{chr(code)}b") == "ab"
    selector = chr(0x180B)  # one after a Mongolian letter is spelling, a row of them is not
    assert safe_text.sanitize(f"\u1820{selector * 3}") == f"\u1820{selector}"
