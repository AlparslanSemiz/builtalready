"""Does the project itself say that it is given up (pure)? GitHub's `archived` flag misses many:
djrobstep/migra is not archived, but its description begins with "DEPRECATED:"."""

import re

from builtalready.core.texts.readme_text import without_comments

DESCRIPTION = 400  # characters that are read
README_START = 1000  # characters: a notice stands at the top, later ones are about parts
RAW_START = 12_000  # characters in which these are looked for
PICTURE = re.compile(  # a linked badge, a picture, an HTML tag, the target of a badge
    r"\[!\[[^\]\n]{0,200}\][(\[][^)\]\n]{0,600}[)\]]\](?:\([^)\n]{0,600}\)|\[[^\]\n]{0,100}\])"
    r"|!\[[^\]\n]{0,200}\][(\[][^)\]\n]{0,600}[)\]]|</?(?!https?:)[a-zA-Z][^<>]{0,600}>"
    r"|^\[[^\]\n]{1,100}\]:\s*\S+$",
    re.MULTILINE,
)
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
    r"|\blooking for a maintained (?:version|fork|alternative)\b"
    # "We announced the deprecation of Atlas Device Sync + Realm SDKs"
    r"|\bannounced the (?:deprecation|discontinuation|end[ -]of[ -]life|sunset(?:ting)?) of\b",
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
    r"\bin \W{0,3}maintenance[ -](?:only[ -])?mode\b"
    r"|(?:^|[>.!?:]\s)(?:status: )?maintenance[ -](?:only[ -])?mode[.:!]"  # a sentence of its own
    r"|\blooking for (?:an? )?new maintainers?\b|\b(?:is|as) (?:now )?a legacy project\b"
    r"|\bnew features (?:are not being|will not be|are no longer(?: being)?) (?:accepted|added)\b",
    re.I,
)
# SheetJS moved to a server of its own and says so in the first lines
NEW_HOME = re.compile(
    r"\b(?:new (?:source )?(?:repo(?:sitory)?|home|location)(?: url)? is(?: now)?(?: at)?"
    r"|(?:this|the) (?:project|repo(?:sitory)?|development|source code) (?:has|have|is|was)"
    r"(?: been)?(?: now)? (?:moved|migrated) to)"
    r"\W{1,4}(?:\[[^\]]{0,60}\]\()?(https://[A-Za-z0-9.-]+/[A-Za-z0-9._/~-]{1,100})",
    re.I,
)
CAPITALS = re.compile(r"^\W*(?:DEPRECATED|UNMAINTAINED|ABANDONED|DISCONTINUED)\b")


def says_so(description: str) -> bool:
    """Does the description declare the project given up?"""
    description = description[:DESCRIPTION]
    return bool(IN_DESCRIPTION.search(description) or CAPITALS.search(description))


def _start(readme: str) -> str:
    """The first lines as plain words: "is **no longer maintained**". Badges and pictures do not
    count: ten of them stood before the notice of html5-qrcode."""
    words = PICTURE.sub(" ", without_comments(readme[:RAW_START]))
    return " ".join(re.sub(r"\*+|(?<!\w)_+|_+(?!\w)", "", words)[:README_START].split())


def readme_says_so(readme: str) -> bool:
    """Does the start of the README say "this project is no longer maintained"?"""
    return bool(NOTICE.search(QUOTED.sub("", _start(readme))))


def is_in_maintenance(readme: str) -> bool:
    """Does the start of the README say that the project is only maintained?"""
    return bool(MAINTENANCE.search(_start(readme)))


def new_home(readme: str) -> str:
    """The address to which the project moved by the first lines of its README; empty if none."""
    found = NEW_HOME.search(QUOTED.sub("", _start(readme)))
    return found[1].rstrip("./") if found else ""
