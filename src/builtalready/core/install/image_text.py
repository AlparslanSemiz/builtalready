"""Container image references in the texts of a repository (pure): the README and compose files.

Every reference comes from text that anybody can write, and its parts go into the addresses of
registry requests. So `parse` is strict and runs before any request: only the hosts in `HOSTS`,
no user info, no port, every path part in the OCI name grammar (lower case, bounded length; a
grammar part cannot hold `..`), and exactly a namespace and a name. Everything else is dropped.

A `${VAR:-default}` anywhere in a reference becomes its default; a variable without one leaves
no tag if it is the whole tag and drops the reference anywhere else (never a silently cut tag).

Every pattern is bounded, and the readers are one forward pass over the lines, so hostile text
takes linear time."""

import re
from typing import NamedTuple

from builtalready.core.texts.readme_text import without_comments

HOSTS = {  # host in a reference: the registry it names
    "docker.io": "docker.io",
    "index.docker.io": "docker.io",
    "ghcr.io": "ghcr.io",
    "quay.io": "quay.io",
    "lscr.io": "lscr.io",
}
REFERENCE_MAX = 255  # characters of an image reference
PART_MAX = 128  # characters of one part of it
TOKENS = 40  # words that are read after `docker run`
PART = re.compile(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*")
TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
DEFAULT = re.compile(r"\$\{[A-Za-z_]\w{0,63}:?-([^}]{1,128})\}")  # ${IMMICH_VERSION:-release}
COMMAND = re.compile(r"\b(?:docker|podman)[ \t]+(?:container[ \t]+)?(?:pull|run|create)[ \t]+")
COMMAND_END = re.compile(r"[^\n`|;&<>]{0,2000}")
VARIABLE = re.compile(r"\$\{?[A-Za-z_]\w{0,63}\}?")  # a whole tag that is a variable: no tag
BOOLEAN = {"--rm", "--detach", "--init", "--interactive", "--tty", "--privileged", "--read-only"}
BOOLEAN |= {"--publish-all", "--quiet", "--no-healthcheck", "--sig-proxy", "--oom-kill-disable"}
SHORT_BOOLEAN = re.compile(r"-[ditPq]{1,5}")  # -d, -it, -dit
VALUED = {  # options of `docker run` whose value is the next word; any other option: no image
    "-p", "--publish", "-v", "--volume", "-e", "--env", "--env-file", "--name", "--restart",
    "--network", "--net", "-u", "--user", "-w", "--workdir", "--mount", "--device", "--cap-add",
    "--cap-drop", "-h", "--hostname", "-l", "--label", "-m", "--memory", "--platform",
    "--entrypoint", "--add-host", "--dns", "--gpus", "--shm-size", "--security-opt",
    "--log-driver", "--log-opt", "--tmpfs", "--ulimit", "--cpus", "--sysctl", "--ipc", "--pid",
    "--runtime", "--group-add", "--volumes-from", "--link", "--expose", "--pull", "--stop-signal",
}  # fmt: skip
ANCHOR = r"(?:&[\w-]{1,64}[ \t]+)?"  # a YAML anchor before the value: `image: &app o/x`
IMAGE_LINE = re.compile(rf"[ \t>*-]{{0,40}}image:[ \t]*{ANCHOR}[\"']?([^\s\"'#]{{1,300}})")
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
KEY = re.compile(rf"(image|build):[ \t]*{ANCHOR}[\"']?([^\s\"'#]{{0,300}})")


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


DEVELOPMENT = re.compile(r"(?:dev|develop|nightly|edge|canary|main|master|unstable|snapshot)")
ONE_PROCESSOR = re.compile(
    r"(?:^|[-_.])(?:arm|arm64|arm64v8|armv[678]l?|armhf|aarch64|amd64|x86_64|i386)$"
)


def _tag(text: str) -> tuple[bool, str | None]:
    """(valid, tag) of a tag whose defaults are filled in: a whole variable gives no tag, a
    variable in a part of it is not valid; `latest` gives no tag (it is what a bare name pulls),
    so does a development build (`dev`, `nightly`),
    and so does the tag of one processor (`v5.6.19-arm`): it would not start on another."""
    if VARIABLE.fullmatch(text):
        return True, None
    if not TAG.fullmatch(text):
        return False, None
    return True, None if text == "latest" or DEVELOPMENT.fullmatch(text) or ONE_PROCESSOR.search(
        text
    ) else text


def _split(reference: str) -> tuple[list[str], str | None] | None:
    """(path parts, tag) of a reference; None for user info, a port, a broken digest or tag."""
    if len(reference) > REFERENCE_MAX or "\\" in reference:
        return None
    reference = DEFAULT.sub(lambda variable: variable[1], reference)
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
    alias = host == "lscr.io" and names[0] != "linuxserver"  # linuxserver's alias of ghcr.io only
    if not host or len(names) != 2 or not valid or alias:
        return None
    return Image(host, names[0], names[1], tag)


def qualified(reference: str) -> bool:
    """Does the reference name its registry (`ghcr.io/o/x`, not `o/x`)?"""
    first, slash, _ = DEFAULT.sub(lambda variable: variable[1], reference).partition("/")
    return bool(slash) and first in HOSTS


def _command_image(rest: str) -> str | None:
    """The image in the words after `docker run` (or pull, create): the first word that is not
    an option or the value of one. After an option that is not known (`BOOLEAN`, `VALUED`) it
    cannot be told whether the next word is its value or the image: no image."""
    skip = False
    for word in rest.split()[:TOKENS]:
        if skip:
            skip = False
        elif not word.startswith("-"):
            return word.strip("\"'").rstrip(".,")
        elif word in VALUED:
            skip = True
        elif "=" not in word and word not in BOOLEAN and not SHORT_BOOLEAN.fullmatch(word):
            return None
    return None


def readme_references(readme: str) -> list[str]:
    """References in a README: `docker run` and `docker pull` commands, `image:` lines, then
    links to a registry page and badges, in this order."""
    text = without_comments(readme).replace("\\\n", " ")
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
    """The `image:` of each service under the top-level `services:` of a compose file (a service
    with `build:`: `_image_of`). Only the direct keys of a service count, not deeper ones."""
    found: list[str] = []
    service: dict[str, str] = {}
    inside, service_indent, key_indent = False, -1, -1
    for line in text.splitlines():
        code = line.split(" #", 1)[0].rstrip()
        if not code.strip() or code.lstrip().startswith("#"):
            continue
        indent = len(code) - len(code.lstrip(" "))
        if indent == 0 or indent <= service_indent:
            found.extend(_image_of(service))
            service = {}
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
    """A service built from the repository has only a local image name, unless the name says
    the registry it is published to (`build:` and `image: ghcr.io/o/x`)."""
    image = service.get("image")
    return [image] if image and ("build" not in service or qualified(image)) else []
