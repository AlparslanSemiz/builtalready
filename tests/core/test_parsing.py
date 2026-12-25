"""Candidate row rules (pure): title search in awesome lists, merging candidates, package
summary, output filter."""

import sys
import unicodedata

from builtalready.core import parsing
from builtalready.core.texts import package_records


def _row(title, description="", link="https://x.dev"):
    return f"- [{title}]({link}) - {description}"


def test_list_search_skips_badges_and_weak_rows_and_stops_at_the_limit():
    swallowed = "\n".join(_row(f"secret scanner {i}") for i in range(7))
    assert len(parsing.search_list(swallowed, "secret scanner")) == 6
    readme = "\n".join(
        [
            _row("Other tool", "a secret scanner"),  # the terms only in the description
            _row("!secret scanner badge"),  # a badge
            _row("secret helper"),  # one of three terms: the threshold is two
            _row("secret scanner tool"),
        ]
    )
    names = [a["name"] for a in parsing.search_list(readme, "secret scanner rotation")]
    assert names == ["secret scanner tool"]


def test_add_fills_an_unknown_none_value_with_a_new_value():
    candidates = {}
    parsing.add_candidates(
        candidates, [parsing.empty_candidate("o/a", "") | {"monthly_downloads": None}], "npm"
    )
    parsing.add_candidates(
        candidates, [parsing.empty_candidate("o/a", "") | {"monthly_downloads": 900}], "crates"
    )
    assert candidates["o/a"]["monthly_downloads"] == 900 and candidates["o/a"]["sources"] == [
        "npm",
        "crates",
    ]


def test_a_github_release_from_another_row_raises_the_release_date_at_once():
    kept = {"name": "o/a", "last_release": "2026-06-17", "github_release": "?"}
    parsing.fill(
        kept, {"name": "o/a", "last_release": "2026-12-15", "github_release": "2026-12-15"}
    )
    assert (kept["last_release"], kept["github_release"]) == ("2026-12-15", "2026-12-15")


def test_package_summary_takes_the_newest_release_and_crate_monthly_downloads():
    packages = [{"latest_release_published_at": t} for t in ("2026-01-05T00", "2026-11-02T00", "?")]
    assert package_records.package_summary(packages)["last_release"] == "2026-11-02"
    crate = package_records.crate_candidate(
        {"name": "x", "recent_downloads": 30}, lambda _address: None
    )
    assert crate["monthly_downloads"] == 10


def test_sanitize_drops_control_and_format_characters_also_inside_data():
    """C0, C1 (CSI U+009B) and Unicode format characters (zero width, direction override,
    isolate, BOM) are dropped; a line break becomes a space; JSON keys and nested text are cleaned
    too."""
    bad = "a\x1b[2J\x9b2J\u200bb\u202ec\u2066d\ufeff\ne"
    assert parsing.sanitize(bad) == "a[2J2Jbcd e"
    data = parsing.sanitize_data({"k\u200f": [bad, 3, None, ("x\x9b",)], "n": True})
    assert data == {"k": ["a[2J2Jbcd e", 3, None, ["x"]], "n": True}


def test_sanitize_drops_a_lone_surrogate_so_that_the_output_can_be_encoded():
    assert parsing.sanitize("a\ud800b").encode() == b"ab"


def test_sanitize_drops_every_cc_and_cf_character_in_a_full_unicode_scan():
    """An independent oracle: every character in Unicode whose `unicodedata` category is Cc or
    Cf (U+061C, U+2060-2064 and U+00AD included) is dropped between two digits; tab and line
    breaks become spaces. The filter's own rule is not used."""
    gap = {"\t", "\n", "\r"}
    remaining = [
        f"U+{code:04X}"
        for code in range(sys.maxunicode + 1)
        if unicodedata.category(k := chr(code)) in {"Cc", "Cf"}
        and parsing.sanitize(f"1{k}2") != ("1 2" if k in gap else "12")
    ]
    assert remaining == []


def test_joiners_stay_only_between_letters_and_emoji():
    """ZWJ and ZWNJ stay with a letter, mark or emoji on both sides (family emoji, Persian
    spelling); elsewhere they are dropped, also next to control or format characters."""
    family, persian = "\U0001f468\u200d\U0001f469\u200d\U0001f467", "\u0645\u06cc\u200c\u062e\u0648"
    assert parsing.sanitize(family) == family and parsing.sanitize(persian) == persian
    assert parsing.sanitize("\u2764\ufe0f\u200d\U0001f525") == "\u2764\ufe0f\u200d\U0001f525"
    with_skin_tone = "\U0001f469\U0001f3fd\u200d\U0001f4bb"  # skin tone (Sk) + ZWJ
    assert parsing.sanitize(with_skin_tone) == with_skin_tone
    for bad in ("\u200da", "a\u200d", "a\u200d\u202eb", "1\u200c2", "a\u200d\u200db"):
        assert "\u200c" not in parsing.sanitize(bad) and "\u200d" not in parsing.sanitize(bad)
