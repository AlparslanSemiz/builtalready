"""A README as plain text (pure): its first lines for a candidate row, its paragraphs for the
judge. The input is untrusted."""

import re
from collections.abc import Iterator


def _plain(text: str, code: bool) -> str:
    """Return Markdown without HTML, images, badges, link targets and marks (and without code
    blocks unless `code`); line breaks stay. The patterns use bounded quantifiers, so an unclosed
    sequence in untrusted input cannot take quadratic time."""
    image = r"!\[[^\[\]\n]{0,300}\]\([^()\s]{0,500}\)"
    fence = "" if code else r"```[^`]{0,2000}```|"
    text = re.sub(rf"{fence}<!--[^>]{{0,500}}-->|<[^<>]{{0,500}}>|{image}", " ", text)
    text = re.sub(r"\[([^\[\]\n]{0,300})\]\([^()\s]{0,500}\)", r"\1", text)
    return re.sub(r"[#*_`>|!]", " ", text)


def readme_intro(text: str, max_: int = 400) -> str:
    """Return the README's first plain text without code blocks (the input is cut first)."""
    return " ".join(_plain(text[: max_ * 20], code=False).split())[:max_]


def paragraphs(text: str, longest: int = 800) -> list[str]:
    """Return the README as plain paragraphs, code included (option lists stand there); a longer
    one is cut, at line ends if possible, into parts of about `longest` characters."""
    parts = []
    for block in re.split(r"\n\s*\n", _plain(text, code=True)):
        part = ""
        for line in _cut_lines(block, longest):
            if part and len(part) + len(line) > longest:
                parts.append(part)
                part = ""
            part = f"{part} {' '.join(line.split())}".strip()
        parts.append(part)
    return [part for part in parts if part]


def _cut_lines(block: str, longest: int) -> Iterator[str]:
    """The block's lines, a longer one in pieces of `longest` characters."""
    for line in block.splitlines():
        for start in range(0, len(line), longest):
            yield line[start : start + longest]
