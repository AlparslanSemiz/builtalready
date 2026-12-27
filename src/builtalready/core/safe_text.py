"""Making outside text safe to print (pure): the one cleaner for the table, JSON and stderr, and the
escaping of table cells and free text."""

import re
import unicodedata
from typing import Any

# Unicode categories control (Cc: C0, C1; ESC, CSI, OSC) and format (Cf: zero width, direction
# overrides and isolates, BOM, soft hyphen, Arabic letter mark) never reach output (`sanitize`):
# no invisible text, no direction tricks; a lone surrogate (Cs) cannot even be written as UTF-8.
# ZWNJ and ZWJ stay only between `SIDE_CATEGORY` chars.
DELETED_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})
JOINER = frozenset({"\u200c", "\u200d"})
SIDE_CATEGORY = ("L", "M", "So", "Sk")  # letter, mark (incl. VS16), emoji and skin tone (prefixes)
# they choose the look of a character (also of a Mongolian letter)
SELECTORS = frozenset(map(chr, (*range(0xFE00, 0xFE10), 0x180B, 0x180C, 0x180D, 0x180F)))
# letters and marks of other categories that show nothing: grapheme joiner, Hangul fillers, Khmer
# inherent vowels, empty Braille cell
BLANK = frozenset(map(chr, (0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0)))
SUPPLEMENT = ("\U000e0100", "\U000e01ef")
ESCAPED = re.compile(r"\\([\\|\[\]()<>`])")  # what `free_text` and `cell` add
FREE = re.compile(r"[\\|\[\]()<>`]")  # Markdown and HTML marks in free text


def _may_touch_joiner(text: str, i: int) -> bool:
    """Tell whether `text[i]` exists and may stand next to a ZWNJ or ZWJ."""
    return 0 <= i < len(text) and unicodedata.category(text[i]).startswith(SIDE_CATEGORY)


def _is_hidden(text: str, i: int) -> bool:
    """A character that no reader sees: a `BLANK` one, a variation selector of the supplement
    (U+E0100 and up), or one selector after another. Rows of them can carry a hidden text."""
    char = text[i]
    if char in BLANK or SUPPLEMENT[0] <= char <= SUPPLEMENT[1]:
        return True
    return char in SELECTORS and i > 0 and text[i - 1] in SELECTORS


def well_formed(text: str) -> str:
    """Replace lone surrogates by `?`: JSON can carry them (`"\\ud800"`), UTF-8 cannot."""
    return text.encode("utf-8", "replace").decode()


def sanitize(text: object) -> str:
    """Clean outside text before output; the one shared filter for the table, JSON, exam report,
    errors and stderr. Tabs and line breaks (U+2028 and U+2029 too) become spaces; other
    characters in `DELETED_CATEGORIES` are dropped, so no terminal escape (such as an OSC 52
    clipboard write) or invisible format character is printed. Only ZWNJ and ZWJ stay, and only
    between letters, marks or emoji in the original text (family emoji, Persian spelling); safety
    comes first."""
    plain = re.sub(r"[\t\n\r\u2028\u2029]", " ", str(text))
    if plain.isascii() and plain.isprintable():
        return plain
    return "".join(
        char
        for i, char in enumerate(plain)
        if (unicodedata.category(char) not in DELETED_CATEGORIES and not _is_hidden(plain, i))
        or (char in JOINER and _may_touch_joiner(plain, i - 1) and _may_touch_joiner(plain, i + 1))
    )


def cell(text: object) -> str:
    """Return a Markdown table cell or row: `sanitize` with `|` escaped."""
    return sanitize(text).replace("|", "\\|")


def free_text(text: object) -> str:
    """Free text of an outside source (name, description, quote): `sanitize` with `|`, backslash,
    `[ ] ( ) < >` and backticks escaped, so that it cannot be a link, image, HTML or code. `cell`
    leaves brackets alone in structured text such as the verdict line."""
    return FREE.sub(r"\\\g<0>", sanitize(text))


def plain(markdown: str) -> str:
    """Take the Markdown escapes out of a line, for a terminal or JSON."""
    return ESCAPED.sub(r"\1", markdown)


def sanitize_data(data: Any) -> Any:  # JSON-like data (dict, list, number, text)
    """Clean JSON output: every nested string, keys included, goes through `sanitize`."""
    if isinstance(data, str):
        return sanitize(data)
    if isinstance(data, dict):
        return {sanitize(key): sanitize_data(value) for key, value in data.items()}
    if isinstance(data, list | tuple):
        return [sanitize_data(value) for value in data]
    return data
