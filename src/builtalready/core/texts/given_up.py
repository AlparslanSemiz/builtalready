"""Does the project itself say that it is given up (pure)? GitHub's `archived` flag misses many:
djrobstep/migra is not archived, but its description begins with "DEPRECATED:"."""

import re

DESCRIPTION = 400  # characters that are read
README_START = 1000  # characters: a notice stands at the top, later ones are about parts
WORD = (
    r"(?:deprecated|unmaintained|abandoned|discontinued|obsolete"
    r"|(?:no longer|not) (?:being |actively )*(?:maintained|supported|developed))"
)
END = (  # "Deprecated: use x", not "Deprecated API finder"
    r"(?:\W*$|\s*[:!.,;)\]\-\u2013\u2014|*/]"
    r"|\s+(?:in favou?r of|use|please|since|as of|see|project|repo\w*|due to|because)\b)"
)
THIS = (
    r"\b(?:this|the) (?:project|repo(?:sitory)?|package|library|plugin|module|tool|app|sdk) "
    rf"(?:is|has been) (?:now |officially |currently )?{WORD}"
)
NOTICE = re.compile(
    rf"{THIS}"
    # "DurableSwarm is now replaced by ..."
    r"|\b(?:is|has been) now (?:replaced|superseded) by\b"
    # "I decided to finish supporting HummusJS", not "to end support for Node 12"
    r"|\bdecided to (?:finish|stop|end|discontinue) "
    r"(?:supporting|maintaining|developing|support|maintenance|development)\b"
    r"(?! (?:for|of|\S+ v?\d))"
    r"|\blooking for a maintained (?:version|fork|alternative)\b",
    re.I,
)
IN_DESCRIPTION = re.compile(
    rf"^\W*(?:{WORD}|archived){END}"  # at the start
    rf"|[\[(*]\s*{WORD}\b[^\])*]*[\])*]"  # in brackets
    rf"|{THIS}"
    # "CasperJS is no longer maintained", not "Fork of x, which is no longer maintained"
    r"|^(?!.*\b(?:fork|which|that|successor|replace\w*|alternative)\b)"
    rf"[^.,;]{{0,40}} is (?:now )?{WORD}"
    rf"|[.!;:\u2013\u2014-]\s*(?:now |currently )?{WORD}\W*$",  # at the end
    re.I,
)
# a list says when it drops a project: owner says "this library is not maintained"
QUOTED = re.compile(r"\"[^\"]{0,200}\"|\u201c[^\u201d]{0,200}\u201d")
# moment is a legacy project in maintenance mode; "a legacy project importer" is not
MAINTENANCE = re.compile(
    r"\bin \W{0,3}maintenance[ -](?:only[ -])?mode\b|\b(?:is|as) (?:now )?a legacy project\b"
    r"|\bnew features (?:are not being|will not be|are no longer(?: being)?) (?:accepted|added)\b",
    re.I,
)
CAPITALS = re.compile(r"^\W*(?:DEPRECATED|UNMAINTAINED|ABANDONED|DISCONTINUED)\b")


def says_so(description: str) -> bool:
    """Does the description declare the project given up?"""
    description = description[:DESCRIPTION]
    return bool(IN_DESCRIPTION.search(description) or CAPITALS.search(description))


def _start(readme: str) -> str:
    """The first lines as plain words: "is **no longer maintained**"."""
    return " ".join(re.sub(r"\*+|(?<!\w)_+|_+(?!\w)", "", readme[:README_START]).split())


def readme_says_so(readme: str) -> bool:
    """Does the start of the README say "this project is no longer maintained"?"""
    return bool(NOTICE.search(QUOTED.sub("", _start(readme))))


def is_in_maintenance(readme: str) -> bool:
    """Does the start of the README say that the project is only maintained?"""
    return bool(MAINTENANCE.search(_start(readme)))
