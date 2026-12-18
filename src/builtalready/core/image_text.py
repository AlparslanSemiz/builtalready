"""Container image references in the texts of a repository (pure): the README and compose files.

Every reference comes from text that anybody can write, and its parts go into the addresses of
registry requests. So `parse` is strict and runs before any request: only the hosts in `HOSTS`,
no user info, no port, every path part in the OCI name grammar (lower case, bounded length; a
grammar part cannot hold `..`), and exactly a namespace and a name. Everything else is dropped.

Every pattern is bounded, and the readers are one forward pass over the lines, so hostile text
takes linear time."""

import re
from typing import NamedTuple

HOSTS = {  # host in a reference: the registry it names
    "docker.io": "docker.io",
    "index.docker.io": "docker.io",
    "ghcr.io": "ghcr.io",
    "quay.io": "quay.io",
    "lscr.io": "lscr.io",
}
REFERENCE_MAX, PART_MAX, TOKENS = 255, 128, 40  # characters; characters; words after `docker run`
PART = re.compile(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*")
TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
DEFAULT = re.compile(r"\$\{[A-Za-z_]\w{0,63}:?-([^}]{1,128})\}")  # ${IMMICH_VERSION:-release}
COMMAND = re.compile(r"\b(?:docker|podman)[ \t]+(?:container[ \t]+)?(?:pull|run|create)[ \t]+")
COMMAND_END = re.compile(r"[^\n`|;&<>]{0,2000}")
FLAGS = {"-d", "-i", "-t", "-it", "-ti", "-dit", "-itd", "-P", "--rm", "--detach", "--init"}
FLAGS |= {"--interactive", "--tty", "--privileged", "--read-only", "--publish-all", "-q"}
IMAGE_LINE = re.compile(r"[ \t>*-]{0,40}image:[ \t]*[\"']?([^\s\"'#]{1,300})")
NAME = r"[\w.-]{1,128}"
LINKS = (  # a link or badge that names an image: pattern, reference made from its groups
    (re.compile(rf"hub\.docker\.com/r/({NAME})/({NAME})"), "docker.io/{}/{}"),
    (re.compile(rf"hub\.docker\.com/_/({NAME})"), "docker.io/library/{}"),
    (
        re.compile(rf"shields\.io/docker/(?:pulls|v|image-size|stars)/({NAME})/({NAME})"),
        "docker.io/{}/{}",
    ),
    (re.compile(rf"\b(ghcr|quay|lscr)\.io/(?:repository/)?({NAME})/({NAME})"), "{}.io/{}/{}"),
    (re.compile(rf"github\.com/([\w-]{{1,39}})/{NAME}/pkgs/container/({NAME})"), "ghcr.io/{}/{}"),
)
BADGE_END = re.compile(r"(?:\.svg|\.png|\.json|\.)$")
KEY = re.compile(r"(image|build):[ \t]*[\"']?([^\s\"'#]{0,300})")


class Image(NamedTuple):
    """A checked image reference. `name` is the full name without a tag (`ghcr.io/o/x`)."""

    host: str
    namespace: str
    repository: str
    tag: str | None

    @property
    def name(self) -> str:
        """The full name without a tag."""
        return f"{self.host}/{self.namespace}/{self.repository}"


def _tag(text: str) -> tuple[bool, str | None]:
    """(valid, tag): a `${VAR:-default}` gives its default; another variable gives no tag;
    `latest` gives no tag (it is what a bare name pulls)."""
    if text.startswith("$"):
        found = DEFAULT.fullmatch(text)
        if not found:
            return True, None
        text = found[1]
    if not TAG.fullmatch(text):
        return False, None
    return True, None if text == "latest" else text


def _split(reference: str) -> tuple[list[str], str | None] | None:
    """(path parts, tag) of a reference; None for user info, a port, a broken digest or tag."""
    if len(reference) > REFERENCE_MAX or "\\" in reference:
        return None
    reference, _, digest = reference.partition("@")
    path, _, tag_text = reference.partition(":")
    valid, tag = _tag(tag_text) if tag_text else (True, None)
    # `ghcr.io@evil.example/a/b` has no digest after the @; in `localhost:5000/a` the "tag" holds
    # a / that no tag can hold
    if (digest and not DIGEST.fullmatch(digest)) or not valid:
        return None
    return path.split("/"), tag


def parse(reference: str) -> Image | None:
    """The image a reference names, or None if it is not a valid reference to an allowed
    registry. `redis` is `docker.io/library/redis`; a digest is dropped, a tag kept."""
    split = _split(reference)
    if split is None or len(split[0]) > 3:
        return None
    parts, tag = split
    is_host = len(parts) > 1 and ("." in parts[0] or parts[0] == "localhost" or len(parts) == 3)
    host, names = (HOSTS.get(parts[0]), parts[1:]) if is_host else ("docker.io", parts)
    names = ["library", *names] if host == "docker.io" and len(names) == 1 else names
    valid = all(len(part) <= PART_MAX and PART.fullmatch(part) for part in names)
    return Image(host, names[0], names[1], tag) if host and len(names) == 2 and valid else None


def _command_image(rest: str) -> str | None:
    """The image in the words after `docker run` (or pull, create): the first word that is not
    an option or the value of one."""
    words = rest.split()[:TOKENS]
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = "=" not in word and word not in FLAGS
        else:
            return word.strip("\"'").rstrip(".,")
    return None


def readme_references(readme: str) -> list[str]:
    """References in a README: `docker run` and `docker pull` commands, `image:` lines, then
    links to a registry page and badges, in this order."""
    text = readme.replace("\\\n", " ")
    found: list[str] = []
    for command in COMMAND.finditer(text):
        rest = COMMAND_END.match(text, command.end())
        if image := _command_image(rest[0] if rest else ""):
            found.append(image)
    for line in text.splitlines():
        if image_line := IMAGE_LINE.match(line):
            found.append(image_line[1])
    for pattern, template in LINKS:  # an address: its case does not matter
        for link in pattern.finditer(text):
            found.append(BADGE_END.sub("", template.format(*link.groups()).lower()))
    return found


def compose_references(text: str) -> list[str]:
    """The `image:` of each service under the top-level `services:` of a compose file. A service
    with `build:` is built from the repository and its image name is only a local name, so it is
    skipped. Only the direct keys of a service count, not keys nested deeper."""
    found: list[str] = []
    service: dict[str, str] = {}
    inside, service_indent, key_indent = False, -1, -1
    for line in text.splitlines():
        code = line.split(" #", 1)[0].rstrip()
        if not code.strip() or code.lstrip().startswith("#"):
            continue
        indent = len(code) - len(code.lstrip(" "))
        if indent == 0 or indent <= service_indent:
            found, service = found + _image_of(service), {}
            if indent == 0:
                inside, service_indent = code.startswith("services:"), -1
            else:
                key_indent = -1
            continue
        if not inside:
            continue
        if service_indent < 0:
            service_indent, key_indent = indent, -1
            continue
        key_indent = indent if key_indent < 0 else key_indent
        if indent == key_indent and (key := KEY.match(code.lstrip())):
            service.setdefault(key[1], key[2])
    return found + _image_of(service)


def _image_of(service: dict[str, str]) -> list[str]:
    return [service["image"]] if service.get("image") and "build" not in service else []
