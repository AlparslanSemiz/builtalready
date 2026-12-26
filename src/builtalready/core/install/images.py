"""Which container image runs a repository, and how strong is the proof? (pure; the reads are in
`sources.registries.container_images`)

A README or compose file names many images: the project's own, and the databases, caches and
servers it needs or talks to (redis-py names `redis`, qdrant-client names `qdrant/qdrant`). An
image is printed with one of two strengths that cannot be mixed up:

- `confirmed_by: "owner"`: the image is `ghcr.io/<owner>/<x>` of the repository's own GitHub owner.
  GitHub ties the namespace to the account, so only the owner can publish there. `<x>` is the
  repository name, or an image that the repository's own text names and that passes the name
  rule. The registry must list a tag (a package without tags answers the token request too). A
  fork's own image there is the fork's.
- `stated_in: "readme" | "compose"` with `confirmed_by: None`: the repository's own text names the
  image, the registry has it, and it is the project's by the name rule. A fork gets no image from
  its text: it names the image of the project it copies.

The name rule (`belongs`; names in lower case, `_` and `.` as `-`, a "common" name is one of
`COMMON` or under 4 letters):
1. Name: the repo name is words of the last part (or its start, in the owner's ghcr.io namespace:
   `lubelogger`), or of the namespace when the last part is that name or common.
2. Owner: the namespace is the owner (separators aside, or one starts with the other: `adguard`),
   the owner is named after the project (go-gitea/gitea), or it is `<repo name>/<common word>`.
3. A common repository name needs the owner as namespace; the owner name then counts as its name.
Among the images found, one named exactly like the repository makes those that only hold the name
among other words side images (`karakeep-chrome`)."""

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Literal

from builtalready.core.candidate import Candidate
from builtalready.core.install.image_text import Image, compose_references, parse, readme_references
from builtalready.core.output_types import Image as Entry
from builtalready.core.output_types import ImageProof, StatedIn
from builtalready.core.safe_text import cell, free_text

SHOWN = 3  # images per candidate
STATED = 4  # stated images that are checked
STALE_DAYS = 3 * 365
COMMON = {
    "server", "app", "core", "api", "web", "cli", "client", "docker", "sdk", "lib", "ui",
    "backend", "frontend", "service", "platform", "engine", "main", "python", "node", "go",
}  # fmt: skip
WORDING: dict[ImageProof | None, str] = {"owner": "published by the GitHub owner"}
Found = tuple[Image, StatedIn | Literal[""]]  # an image and where the text names it ("": not named)
STATED_WORDING: dict[StatedIn | None, str] = {
    "readme": "named in its README",
    "compose": "named in its compose file",
}


def _words(text: str) -> list[str]:
    return [word for word in re.split(r"[-_.]+", text.lower()) if word]


def _holds(words: list[str], part: list[str]) -> bool:
    """Does `words` hold `part` as a run of whole words?"""
    size = len(part)
    return size > 0 and any(words[i : i + size] == part for i in range(len(words) - size + 1))


def is_common(repo: str) -> bool:
    """Does the repository name say too little to tell its image (`COMMON`, under 4 letters)?"""
    name = "-".join(_words(repo.split("/")[1]))
    return name in COMMON or len(name.replace("-", "")) < 4


def _squashed(text: str) -> str:
    return "".join(_words(text))


def _named(image: Image, repo: str) -> bool:
    """Rule 1: the name. Through the namespace only if the last part says nothing else
    (`vaultwarden/server`, not the side image `appwrite/hansi`)."""
    name = repo.split("/")[1]
    wanted, last = _words(name), _words(image.repository)
    plain = last == wanted or "-".join(last) in COMMON
    start = is_owners(image, repo) and _squashed(image.repository).startswith(_squashed(name))
    return _holds(last, wanted) or (plain and _holds(_words(image.namespace), wanted)) or start


def _owned(image: Image, repo: str) -> bool:
    """Rule 2: more than a shared word ties the image to the repository's owner (a wrapper
    `someone/ollama` does not get `ollama/ollama`)."""
    owner, name = (_squashed(part) for part in repo.split("/"))
    space = _squashed(image.namespace)
    short = min(len(space), len(owner))
    same = space == owner or (short >= 4 and (space.startswith(owner) or owner.startswith(space)))
    project = space == name and "-".join(_words(image.repository)) in COMMON
    return same or name in owner or project


def belongs(image: Image, repo: str) -> bool:
    """The name rule (rules 1 to 3 of the module text): is the image the project's?"""
    owner = repo.lower().split("/")[0]
    if is_common(repo):
        mine = _named(image, repo) or _words(image.repository) == _words(owner)
        return image.namespace == owner and mine
    return _named(image, repo) and _owned(image, repo)


def _main_only(found: list[Found], repo: str) -> list[Found]:
    """If an image is named exactly like the repository, the images whose last part only holds
    the name among other words are side images (`karakeep-chrome` next to `karakeep`)."""
    wanted = _words(repo.split("/")[1])
    if all(_words(image.repository) != wanted for image, _ in found):
        return found
    return [
        (image, source)
        for image, source in found
        if (last := _words(image.repository)) == wanted or not _holds(last, wanted)
    ]


def is_owners(image: Image, repo: str) -> bool:
    """Is the image in the repository owner's own ghcr.io namespace?"""
    return image.host == "ghcr.io" and image.namespace == repo.split("/", maxsplit=1)[0].lower()


def owner_images(repo: str) -> list[Image]:
    """The image to try in the owner's namespace without any text: the repository name. (The
    owner name only if the repository's text names it: a side repository `myproduct/app` may be
    a mobile app, not the product's image.)"""
    image = parse(f"ghcr.io/{repo.lower()}")
    return [image] if image else []


def stated(readme: str, compose: Iterable[str], repo: str, fork: bool | None) -> list[Found]:
    """(image, where) for the images the repository's text names that pass the name rule:
    README first, then the compose files; one entry per image, with the first tag stated. At
    most `STATED`. None for a fork, and if it is not known whether the repository is one."""
    if fork is not False:
        return []
    in_readme: list[tuple[StatedIn, str]] = [("readme", ref) for ref in readme_references(readme)]
    in_compose: list[tuple[StatedIn, str]] = [
        ("compose", ref) for text in compose for ref in compose_references(text)
    ]
    named = in_readme + in_compose
    first: dict[str, Found] = {}
    for source, reference in named:
        image = parse(reference)
        if image is None or not belongs(image, repo):
            continue
        known = first.get(image.name)
        if known is None:
            first[image.name] = (image, source)
        elif known[0].tag is None and image.tag:
            first[image.name] = (known[0]._replace(tag=image.tag), known[1])
    return list(first.values())[:STATED]


def is_stale(updated: object, today: date) -> bool:
    """Was the image last updated more than `STALE_DAYS` ago (Docker Hub's `last_updated`)?"""
    try:
        return (today - date.fromisoformat(str(updated)[:10])).days > STALE_DAYS
    except ValueError:
        return False  # no date: the registry did not say


def decide(repo: str, named: list[Found], found: Mapping[str, bool]) -> list[Entry]:
    """The images to print: owner-confirmed first, then stated ones, at most `SHOWN`. `found`
    tells for each checked image name whether the registry has it (with a tag for ghcr.io); an
    image that was not checked is left out. Side images are told among the images found."""
    stated_in = {image.name for image, _ in named}
    owned: list[Found] = [
        (image, "") for image in owner_images(repo) if image.name not in stated_in
    ]
    present: list[Found] = [pair for pair in [*owned, *named] if found.get(pair[0].name)]
    entries: list[tuple[bool, Entry]] = []
    for image, source in _main_only(present, repo):
        mine = is_owners(image, repo)
        entries.append((not mine, _entry(image, source, mine)))
    return [entry for _, entry in sorted(entries, key=lambda pair: pair[0])][:SHOWN]


def _entry(image: Image, source: StatedIn | Literal[""], mine: bool) -> Entry:
    """The output form of an image. The keys keep the order of the JSON output: name, tag,
    confirmed_by, stated_in; `tag` and `stated_in` only if known."""
    entry: Entry = {"name": image.name, "tag": image.tag or "", "confirmed_by": None}
    if not image.tag:
        del entry["tag"]
    entry["confirmed_by"] = "owner" if mine else None
    if source:
        entry["stated_in"] = source
    return entry


def labels(candidate: Candidate) -> list[str]:
    """Table text of the images of a candidate: `name:tag (image, <proof>)`."""
    rows = []
    for entry in candidate.get("images") or []:
        tag = entry.get("tag")
        name = free_text(entry["name"] + (f":{tag}" if tag else ""))
        proof = WORDING.get(entry["confirmed_by"]) or STATED_WORDING.get(entry.get("stated_in"))
        rows.append(f"{cell(name)} (image, {proof})")
    return rows
