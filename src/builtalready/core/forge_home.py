"""Where a mirrored or archived GitHub repository says its project lives (pure).

Two labels from fields the GitHub record already has, without any request:

- `mirror_label`: the description says the repository is a mirror ("[mirror]", "mirror of …",
  "Unofficial Mirror", "read-only mirror", "Mirrors Only"); "unofficial mirror" when it also says
  it is not official. A verb ("mirrors your dotfiles") or a part of a word ("mirrorlist") is not
  a mirror.
- `home`: an archived or mirror repository whose `homepage` is a project on another code forge
  names that address as where the project lives now. Forges recognised by their host only:
  gitlab.com, `gitlab.<name>.<tld>` instances (GNOME, freedesktop, Tor, Arch …), salsa.debian.org,
  invent.kde.org, framagit.org, codeberg.org, and sr.ht with its sub-hosts. A Gitea or Forgejo
  instance under another name (and a GitLab instance whose host says nothing) cannot be told from
  a web site by its name, so it is left out. The address is the repository owner's text: it is
  never requested, and only https with a plain host and path of at most `ADDRESS_MAX` characters
  passes."""

import re
import urllib.parse

from builtalready.core.parsing import Candidate, is_repo

ADDRESS_MAX = 200
GITLAB_HOSTS = frozenset({"gitlab.com", "salsa.debian.org", "invent.kde.org", "framagit.org"})
GITLAB_INSTANCE = re.compile(r"gitlab\.(?!xn--|github\.|gitlab\.)[a-z0-9-]{1,63}\.[a-z]{2,63}")
SEGMENT = re.compile(r"(?!\.\.?$)[A-Za-z0-9._~-]{1,100}")
MIRROR = re.compile(  # each form says "this repository is a mirror", not "it makes mirrors"
    r"[\[(]\s*mirror(?:ed)?\b"  # "[mirror] …", "(mirror of …)", "(MIRROR, see …)"
    r"|^\W*(?:this is )?(?:an? |the )?(?:(?:read-?only|unofficial|official|git|github) )?"
    r"mirror of\b"  # "Mirror of the IntelliJ SDK …", "A read-only mirror of …"
    r"|\b(?:unofficial|read-?only|official) mirror\b|\bmirrors? only\b|\bmirrored from\b"
    r"|\bthis (?:repo |repository )?(?:is (?:an? |the )?(?:[\w-]+ )?)?mirror\b",
)
UNOFFICIAL = re.compile(r"\b(?:unofficial|not (?:an )?official)\b")


def mirror_label(description: object) -> str:
    """Return "mirror", "unofficial mirror" or "" for a repository's description."""
    text = " ".join(str(description or "").lower().split())[:1000]
    if not MIRROR.search(text):
        return ""
    return "unofficial mirror" if UNOFFICIAL.search(text) else "mirror"


def forge_address(address: object) -> str | None:
    """Return the cleaned address of a project on a known code forge (https, no user info, port,
    query or fragment, a path of at least two plain segments; `~user/name` on sr.ht), else None."""
    if not isinstance(address, str) or len(address) > ADDRESS_MAX:
        return None
    try:
        parts = urllib.parse.urlsplit(address.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    segments = parts.path.strip("/").split("/")
    plain = (
        parts.scheme == "https"
        and parts.netloc.lower() == host  # no user info, no port
        and not (parts.query or parts.fragment)
        and len(segments) >= 2
        and all(SEGMENT.fullmatch(segment) for segment in segments)
    )
    if not plain or not _is_forge(host, segments[0]):
        return None
    return f"https://{host}/{'/'.join(segments)}"


def _is_forge(host: str, owner: str) -> bool:
    if host == "sr.ht" or host.endswith(".sr.ht"):
        return owner.startswith("~") and host.count(".") <= 2
    return host in GITLAB_HOSTS or host == "codeberg.org" or bool(GITLAB_INSTANCE.fullmatch(host))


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
