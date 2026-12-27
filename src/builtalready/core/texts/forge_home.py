"""Where a mirrored or archived GitHub repository says its project lives (pure).

Two labels from fields the GitHub record already has, without any request:

- `mirror_label`: the description says what the repository IS: a mirror. The phrase must be the
  subject at the start of the description or of a sentence ("Mirror of …", "Unofficial GitHub
  mirror", "Read-only mirror of …", "This repository is a mirror of …", "Mirror: https://…"), or
  a tag in brackets ("[mirror]", "(mirror of …)", "(mirrored from GitLab)"). A mention elsewhere
  ("Main repository (read-only mirror at Codeberg)"), a negation ("Not a read-only mirror"), a
  verb or a tool ("Mirrors your dotfiles", "smart mirror", "mirror selector", "HTTPS mirrors
  only") is not a mirror: a missed mirror costs less than a real home labelled as one.
  "unofficial mirror" only when that phrase itself says so.
- `home`: an archived or mirror repository whose `homepage` is a project on a host of `HOSTS`
  names that address as where the project lives now. The list is short on purpose: only
  well-known public forges of free software projects; a host that merely starts with `gitlab.`
  can be anybody's. The address is the repository owner's text and is never requested; it must
  be plain ASCII of a fixed alphabet (`SAFE`), so it needs no escaping in a table, JSON or a
  terminal."""

import re
import urllib.parse

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo

ADDRESS_MAX = 200
SOURCEHUT = frozenset({"sr.ht", "git.sr.ht", "hg.sr.ht"})  # project hub, git and hg repositories
HOSTS = SOURCEHUT | {
    "gitlab.com", "gitlab.gnome.org", "gitlab.freedesktop.org", "gitlab.torproject.org",
    "gitlab.archlinux.org", "gitlab.alpinelinux.org", "gitlab.xfce.org", "invent.kde.org",
    "salsa.debian.org", "framagit.org", "codeberg.org",
}  # fmt: skip
SAFE = re.compile(r"[A-Za-z0-9.:/_~-]+")  # every character an address may have
SEGMENT = re.compile(r"(?!\.\.?$)[A-Za-z0-9._-]{1,100}")
OWNER = re.compile(r"~[A-Za-z0-9._-]{1,99}")  # a sourcehut owner
MODIFIERS = (  # "a", "the", "this", then at most three of these words before "mirror"
    r"(?:(?:an?|the|this) )?"
    r"(?:(?:unofficial|official|read[- ]only|automated|automatic|git|github|gitlab) ){0,3}"
)
SUBJECT = (  # at the start of the description or of a sentence
    r"(?:^[^a-z]*|[.;!?] )(?:this (?:repo |repository )?is )?"
    r"(?:(?:automatically )?mirrored from\b|live clone of https?://|"
    rf"{MODIFIERS}mirror(?: of\b| from\b|:| is\b| ?[,.;(\[]|$))"
)
TAG = rf"[\[(] ?(?:not official, mirrors only\b|{MODIFIERS}mirror(?:ed)?(?: of\b| from\b|[\]),:]))"
MIRROR = re.compile(f"{SUBJECT}|{TAG}")
UNOFFICIAL = re.compile(r"unofficial|not official")


def mirror_label(description: object) -> str:
    """Return "mirror", "unofficial mirror" or "" for a repository's description."""
    text = " ".join(str(description or "").lower().split())[:1000]
    if not (found := MIRROR.search(text)):
        return ""
    return "unofficial mirror" if UNOFFICIAL.search(found.group(0)) else "mirror"


def forge_address(address: object) -> str | None:
    """Return the address of a project on a host of `HOSTS` (https, no user info, port, query or
    fragment, at least two plain path segments, `~owner/name` on sourcehut), else None. Any
    character outside `SAFE` is refused before parsing (`urlsplit` would drop tabs and line
    breaks, and an empty `?` or `#`)."""
    if not isinstance(address, str) or len(address) > ADDRESS_MAX:
        return None
    if not SAFE.fullmatch(address):
        return None
    parts = urllib.parse.urlsplit(address)
    host, segments = parts.hostname or "", parts.path.strip("/").split("/")
    plain = (
        parts.scheme == "https"
        and parts.netloc.lower() == host  # no user info, no port
        and host in HOSTS
        and len(segments) >= 2
        and all(SEGMENT.fullmatch(segment) for segment in segments[1:])
        and bool((OWNER if host in SOURCEHUT else SEGMENT).fullmatch(segments[0]))
    )
    return f"https://{host}/{'/'.join(segments)}" if plain else None


def home(candidate: Candidate) -> str | None:
    """The forge address an archived or mirror GitHub repository gives as its homepage."""
    if not is_repo(candidate["name"]):
        return None
    if not (candidate.get("archived") is True or mirror_label(candidate.get("description"))):
        return None
    return forge_address(candidate.get("homepage"))


def notes(candidate: Candidate) -> list[str]:
    """Quality notes: the mirror label, and where the project lives (marked as not checked)."""
    label = mirror_label(candidate.get("description")) if is_repo(candidate["name"]) else ""
    address = home(candidate)
    lives = [f"lives at {address} (its GitHub homepage, not checked)"] if address else []
    return ([label] if label else []) + lives
