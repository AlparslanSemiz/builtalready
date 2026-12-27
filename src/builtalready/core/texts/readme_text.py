"""A README as plain text (pure): its first lines for a candidate row, its paragraphs for the
judge. The input is untrusted."""

import re
from collections.abc import Iterator

from builtalready.core.judgment.negation_words import NEGATED, WEAK

LICENSE = re.compile(  # "licensed under the MIT License", "The MIT License (MIT)"
    r"(?:(?:licen[sc]ed|released|distributed|available) under (?:the )?(?:terms of )?(?:the )?|"
    r"^\W{0,8}(?:the )?(?=MIT Licen[sc]e))"
    r"(MIT|Apache(?:[ -]License)?(?:,? Version)?[ -]2(?:\.0)?|(?:2|3)-Clause BSD|BSD|"
    r"(?:GNU )?[AL]?GPL(?:[ -]?v?[23](?:\.0)?)?|MPL(?:[ -]2\.0)?|ISC|Unlicense)\b",
    re.I | re.M,
)


STARS = re.compile(r"(?m)^([ \t]{0,12})[*+] ")  # `_plain` takes the stars away
ITEM = re.compile(r"[ \t]*(?:-|\d{1,3}[.)])[ \t]")


def stated_license(readme: str) -> str:
    """Return the license that the README says the project is under, else "". A hint for a
    repository without a license file, never the project's license itself."""
    found = LICENSE.search(readme)
    return " ".join(found[1].split()) if found else ""


def without_comments(text: str) -> str:
    """Return the text without its HTML comments. Nobody who reads the page sees them, so they
    prove nothing and name no package. A comment that is never closed stays as text. Plain
    searches instead of a pattern: a comment has no limit, and the time grows only with the text."""
    kept, end = [], 0
    while (start := text.find("<!--", end)) >= 0:
        close = text.find("-->", start + 2)  # `<!-->` is a whole comment
        if close < 0:
            break
        kept.append(text[end:start])
        end = close + 3
    return " ".join([*kept, text[end:]])


def _plain(text: str, code: bool) -> str:
    """Return Markdown, whose comments are already gone, without HTML, images, badges, link
    targets and marks (and without code blocks unless `code`); line breaks stay. The patterns use
    bounded quantifiers, so an unclosed sequence in untrusted input cannot take quadratic time."""
    image = r"!\[[^\[\]\n]{0,300}\]\([^()\s]{0,500}\)"
    fence = "" if code else r"```[^`]{0,2000}```|"
    text = re.sub(rf"{fence}<[^<>]{{0,500}}>|{image}", " ", text)
    text = re.sub(r"\[([^\[\]\n]{0,300})\]\([^()\s]{0,500}\)", r"\1", text)
    # `[//]: # (text)` and link targets: GitHub does not show them
    text = re.sub(r"(?m)^ {0,3}\[[^\[\]\n]{1,300}\]:[^\n]*$", " ", text)
    return re.sub(r"[#*_`>|!]", " ", text)


def readme_intro(text: str, limit: int = 400) -> str:
    """Return the README's first plain text without comments and code blocks (the rest is cut)."""
    text = without_comments(text)[: limit * 20]
    return " ".join(_plain(text, code=False).split())[:limit]


def paragraphs(text: str, longest: int = 800) -> list[str]:
    """Return the README as plain paragraphs, code included (option lists stand there); a longer
    one is cut, at line ends if possible, into parts of about `longest` characters."""
    parts = []
    text = STARS.sub(r"\1- ", without_comments(text))
    for block in map(_separate_items, re.split(r"\n\s*\n", _plain(text, code=True))):
        part = ""
        for line in _cut_lines(block, longest):
            if part and len(part) + len(line) > longest:
                parts.append(part)
                part = ""
            part = f"{part} {' '.join(line.split())}".strip()
        parts.append(part)
    return [part for part in parts if part]


def _separate_items(block: str) -> str:
    """The block with a full stop between the items of a list: "Add missing commas" says nothing
    about the next item. Not under a line that denies what follows ("Not supported:")."""
    lines = block.splitlines()
    leads = [line for line in lines if not ITEM.match(line) or line.rstrip().endswith(":")]
    if (NEGATED | WEAK) & set(re.findall(r"\w+", " ".join(leads).casefold())):
        return block
    kept: list[str] = []
    for line in lines:
        ends = not kept or kept[-1].rstrip().endswith((".", ":", ";", "?"))
        if ITEM.match(line) and not ends:
            kept[-1] = f"{kept[-1].rstrip()}."
        kept.append(line)
    return "\n".join(kept)


def _cut_lines(block: str, longest: int) -> Iterator[str]:
    """The block's lines, a longer one in pieces of `longest` characters."""
    for line in block.splitlines():
        for start in range(0, len(line), longest):
            yield line[start : start + longest]


# a sentence such as "the model weights use a modified OpenRAIL-M license"
WEIGHTS = re.compile(
    r"\bweights?\b[^.\n]{0,100}\blicen[cs]ed?\b|\blicen[cs]ed?\b[^.\n]{0,60}\bweights\b|\bopenrail",
    re.IGNORECASE,
)


# "subject to terms that prohibit commercial use", "free for non-commercial use only"
NO_COMMERCE = re.compile(
    r"\b(?:prohibit|forbid|exclud|restrict)\w*\s+(?:any\s+|its\s+|the\s+)?commercial\s+use"
    r"|\bnot\s+(?:be\s+)?(?:for|used\s+for|permit(?:ted)?\s+for|allowed\s+for)\s+commercial\s+(?:use|purposes)"
    r"|\bcommercial\s+use\s+(?:is\s+)?(?:not\s+(?:permitted|allowed)|prohibited|forbidden)"
    r"|\b(?:free|licensed|only)\s+for\s+non-?commercial\b"
    r"|\bcc[ -]by[ -]nc\b"  # BirdNET: the code is MIT, some of its models are not
    r"|\bnon-?commercial\s+(?:use\s+only|licen[cs]e)\b",
    re.IGNORECASE,
)


# a product with a license key, such as unioffice
SOLD = re.compile(
    r"\bis\s+a\s+commercial\s+(?:product|library|software)\b"
    r"|\brequires?\s+an?\s+(?:paid\s+|commercial\s+|valid\s+)*licen[cs]e\s+(?:code|key)\b"
    r"|\bend[- ]user\s+licen[cs]e\s+agreement\b",
    re.IGNORECASE,
)


def is_sold(readme: str) -> bool:
    """Does the README call the project a commercial product or ask for a license key?"""
    return SOLD.search(" ".join(readme.split())) is not None


def restricts_commerce(readme: str) -> bool:
    """Does the README forbid commercial use, of all or of a part? GitHub's license field is that
    of the wrapper (snaphu-py: Apache-2.0 around code with such terms)."""
    # a row of a table speaks of the things it lists
    own = re.sub(r"(?m)^\s*\|.*$", " ", readme)
    plain = " ".join(re.sub(r"(?m)^\s*>|[*_`]", " ", own).split())
    return NO_COMMERCE.search(plain) is not None


def has_weights_license(readme: str) -> bool:
    """Does the README name a license of the model weights? The license that GitHub shows is that of
    the code, and the weights often forbid some commercial use."""
    return WEIGHTS.search(readme) is not None


DUAL = re.compile(
    r"\b(?:dual|double|multi)[- ]licen[sc]ed\b|\blicen[sc]ed\s+under\s+either\b", re.IGNORECASE
)


def is_dual_licensed(readme: str) -> bool:
    """Does the README let you choose between licenses? GitHub names one file of them (RocksDB:
    GPL-2.0, with Apache-2.0 beside it)."""
    return DUAL.search(readme) is not None
