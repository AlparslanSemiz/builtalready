"""Which container image runs a repository, and how strong is the proof? (pure; the reads are in
`sources.container_images`)

A README or compose file names many images: the project's own, and the databases, caches and
servers it needs or talks to (redis-py names `redis`, qdrant-client names `qdrant/qdrant`). An
image is printed with one of two strengths that cannot be mixed up:

- `confirmed_by: "owner"`: the image is `ghcr.io/<owner>/<x>` of the repository's own GitHub owner.
  GitHub ties the namespace to the account, so only the owner can publish there. `<x>` is the
  repository name, the owner name if the repository name says nothing (`OWNER_WORDS`:
  home-assistant/core), or an image the repository's own text names that passes the name rule.
  The registry must list a tag (a package without tags answers the token request too).
- `stated_in: "readme" | "compose"` with `confirmed_by: None`: the repository's own text names the
  image, the registry has it, and it is the project's by name (`belongs`). A fork gets no image
  from its text: it names the image of the project it copies.

`belongs` is the one name rule: the repository name (lower case, `_` and `.` as `-`) appears as
whole words in the image's last part, or in its namespace if the last part is the same name or a
common word (`vaultwarden/server`); an image named exactly like the repository makes the images
that only hold the name among other words side images. A repository name that is one common
word or shorter than 4 letters (`COMMON`) also needs the owner as the image's namespace."""

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from builtalready.core.image_text import Image, compose_references, parse, readme_references
from builtalready.core.parsing import Candidate, cell, free_text

SHOWN, STATED, STALE_DAYS = 3, 4, 3 * 365  # images per candidate; stated ones checked; days
COMMON = {
    "server", "app", "core", "api", "web", "cli", "client", "docker", "sdk", "lib", "ui",
    "backend", "frontend", "service", "platform", "engine", "main", "python", "node", "go",
}  # fmt: skip
OWNER_WORDS = {"server", "app", "core", "docker", "backend", "service", "platform", "engine"}
WORDING = {"owner": "published by the GitHub owner"}
STATED_WORDING = {"readme": "named in its README", "compose": "named in its compose file"}
Entry = dict[str, Any]  # name, tag (optional), confirmed_by, stated_in (optional)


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


def belongs(image: Image, repo: str) -> bool:
    """The name rule (see the module text): is the image the project's by its name? Through the
    namespace only if the last part says nothing else (`vaultwarden/server`, not the side image
    `appwrite/hansi`)."""
    owner, name = repo.lower().split("/")
    wanted, last = _words(name), _words(image.repository)
    plain = last == wanted or "-".join(last) in COMMON
    found = _holds(last, wanted) or (plain and _holds(_words(image.namespace), wanted))
    return found and (not is_common(repo) or image.namespace == owner)


def _main_only(found: list[tuple[Image, str]], repo: str) -> list[tuple[Image, str]]:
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
    """The images to try in the owner's namespace: the repository name, and the owner name if the
    repository name is one of `OWNER_WORDS`."""
    owner, name = repo.lower().split("/")
    names = [name, owner] if "-".join(_words(name)) in OWNER_WORDS else [name]
    found = (parse(f"ghcr.io/{owner}/{x}") for x in names)
    return [image for image in found if image is not None]


def stated(
    readme: str, compose: Iterable[str], repo: str, fork: bool | None
) -> list[tuple[Image, str]]:
    """(image, where) for the images the repository's text names that pass the name rule:
    README first, then the compose files; one entry per image, with the first tag stated. At
    most `STATED`. None for a fork, and if it is not known whether the repository is one."""
    if fork is not False:
        return []
    named = [("readme", reference) for reference in readme_references(readme)]
    named += [("compose", ref) for text in compose for ref in compose_references(text)]
    first: dict[str, tuple[Image, str]] = {}
    for source, reference in named:
        image = parse(reference)
        if image is None or not belongs(image, repo):
            continue
        known = first.get(image.name)
        if known is None:
            first[image.name] = (image, source)
        elif known[0].tag is None and image.tag:
            first[image.name] = (known[0]._replace(tag=image.tag), known[1])
    return _main_only(list(first.values()), repo)[:STATED]


def is_stale(updated: object, today: date) -> bool:
    """Was the image last updated more than `STALE_DAYS` ago (Docker Hub's `last_updated`)?"""
    try:
        return (today - date.fromisoformat(str(updated)[:10])).days > STALE_DAYS
    except ValueError:
        return False  # no date: the registry did not say


def decide(repo: str, named: list[tuple[Image, str]], found: Mapping[str, bool]) -> list[Entry]:
    """The images to print: owner-confirmed first, then stated ones, at most `SHOWN`. `found`
    tells for each checked image name whether the registry has it (with a tag for ghcr.io); an
    image that was not checked is left out."""
    stated_in = {image.name: (image, source) for image, source in named}
    owned = [image for image in owner_images(repo) if image.name not in stated_in]
    entries: list[tuple[bool, Entry]] = []
    for image, source in [*((image, "") for image in owned), *named]:
        if not found.get(image.name):
            continue
        entry: Entry = {"name": image.name} | ({"tag": image.tag} if image.tag else {})
        mine = is_owners(image, repo)
        entry["confirmed_by"] = "owner" if mine else None
        entries.append((not mine, entry | ({"stated_in": source} if source else {})))
    return [entry for _, entry in sorted(entries, key=lambda pair: pair[0])][:SHOWN]


def labels(candidate: Candidate) -> list[str]:
    """Table text of the images of a candidate: `name:tag (image, <proof>)`."""
    rows = []
    for entry in candidate.get("images") or []:
        name = free_text(entry["name"] + (f":{entry['tag']}" if entry.get("tag") else ""))
        proof = WORDING.get(entry["confirmed_by"]) or STATED_WORDING.get(entry.get("stated_in"))
        rows.append(f"{cell(name)} (image, {proof})")
    return rows
