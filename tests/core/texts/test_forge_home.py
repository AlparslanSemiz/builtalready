"""Where a mirrored or archived repository says its project lives, and the mirror label."""

import pytest

from builtalready.core import safe_text
from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.texts import forge_home
from builtalready.core.view import json_view, render
from tests import factories


@pytest.mark.parametrize(
    ("description", "label"),
    [  # descriptions as GitHub gave them for the forge needs
        ("[mirror] Day/night gamma adjustments for Wayland (https://sr.ht/~k/x)", "mirror"),
        ("27.8.26 Unofficial Mirror: A fast, lightweight terminal", "unofficial mirror"),
        ("Tor, in Rust. [NOT Official, Mirrors Only, NO PR here] ", "unofficial mirror"),
        ("A simple, fast and reliable Matrix server (MIRROR, see https://conduit.rs )", "mirror"),
        ("A TUI display manager (mirror of https://codeberg.org/fairyglade/ly).", "mirror"),
        ("Mirror of the IntelliJ SDK Docs Code Samples", "mirror"),
        ("Read-only mirror of https://gitlab.gnome.org/World/x", "mirror"),
        ("This repository is a read-only mirror of the GitLab project", "mirror"),
        ("THIS MIRROR IS NO LONGER UPDATED. Application launcher for Wayland", "mirror"),
        ("FireDragon is a privacy-focused web browser (mirrored from GitLab)", "mirror"),
        ("Automatically mirrored from https://gitlab.com/x/y", "mirror"),
        ("Fast terminal. Mirror of https://codeberg.org/dnkl/foot", "mirror"),
        ("Automated mirror of https://gitlab.com/org/repo", "mirror"),
        ("Read only mirror of https://gitlab.com/org/repo", "mirror"),
        ("Unofficial GitHub mirror", "unofficial mirror"),
        ("Mirror: https://gitlab.com/org/repo", "mirror"),
        ("Official mirror (not an official support channel)", "mirror"),
        # a real home that names its mirror, a negation, a tool that uses mirrors: no label
        ("Main repository (read-only mirror at Codeberg)", ""),
        ("Main repo; official mirror at gitlab.com/x/y", ""),
        ("Not a read-only mirror, actively maintained fork", ""),
        ("This is a smart mirror for Raspberry Pi", ""),
        ("Use this mirror selector for Arch Linux", ""),
        ("Package downloader using HTTPS mirrors only", ""),
        ("(Mirror-Sync) Synchronize directories", ""),
        ("[Mirror Mode] Wayland output mirroring", ""),
        # a verb, a part of another word, or a tool that makes mirrors: no label
        ("Mirrors your dotfiles to a git repository", ""),
        ("Mirror your Android screen to the desktop", ""),
        ("Generate a pacman mirrorlist from the fastest servers", ""),
        ("Kafka MirrorMaker 2 connectors", ""),
        ("A tool to create a mirror of a git repository on GitLab", ""),
        ("Screen mirror for Android", ""),
        ("", ""),
        (None, ""),
    ],
)  # fmt: skip
def test_mirror_label_reads_only_a_description_that_calls_itself_a_mirror(description, label):
    assert forge_home.mirror_label(description) == label


@pytest.mark.parametrize(
    ("address", "cleaned"),
    [
        ("https://sr.ht/~kennylevinsen/wlsunset/", "https://sr.ht/~kennylevinsen/wlsunset"),
        ("https://git.sr.ht/~sircmpwn/aerc", "https://git.sr.ht/~sircmpwn/aerc"),
        ("https://gitlab.com/w0lff/shikane", "https://gitlab.com/w0lff/shikane"),
        ("https://GitLab.GNOME.org/World/Authenticator", "https://gitlab.gnome.org/World/Authenticator"),
        ("https://codeberg.org/dnkl/foot/", "https://codeberg.org/dnkl/foot"),
        ("https://salsa.debian.org/debian/devscripts", "https://salsa.debian.org/debian/devscripts"),
        # not a forge project, or not plain
        ("http://gitlab.com/a/b", None),
        ("https://a<b>`c`.sr.ht/~u/r", None),
        ("https://a\x9b2J.sr.ht/~u/r", None),
        ("https://a\u202eb.sr.ht/~u/r", None),
        ("https://a|b.sr.ht/~u/r", None),
        ("https://sr.ht/~/r", None),
        ("https://pages.sr.ht/~u/r", None),
        ("https://gitlab.com/~u/r", None),  # "~" only for a sourcehut owner
        ("https://gitlab.evil.example/org/tool", None),
        ("https://gitlab.pages.dev/org/tool", None),
        ("https://git\tlab.com/a/b", None),
        ("https://gitlab.com/a\nb/c", None),
        ("https://gitlab.com/a/b?", None),
        ("https://gitlab.com/a/b#", None),
        ("https://user:pw@gitlab.com/a/b", None),
        ("https://gitlab.com:8443/a/b", None),
        ("javascript:alert(1)//gitlab.com/a/b", None),
        ("https://gitlab.com/a/b?ref=x", None),
        ("https://gitlab.com/a/b#readme", None),
        ("https://gitlab.com/a/b c", None),
        ("https://gitlab.com/a/%2e%2e/b", None),
        ("https://gitlab.com/a/../b", None),
        ("https://gitlab.com/" + "a/" * 100 + "b", None),
        ("https://gitlab.com/shikane", None),  # no project
        ("https://codeberg.org", None),
        ("https://github.com/JetBrains/intellij-sdk-docs/tree/main/code_samples", None),
        ("https://docs.gitlab.com/ee/api/x", None),
        ("https://user.gitlab.io/project/x", None),
        ("https://gitlab.github.io/a/b", None),
        ("https://gitlab.com.evil.example/a/b", None),
        ("https://gitlab.xn--gnme-yqa.org/World/x", None),
        ("https://gitl\u0430b.com/a/b", None),  # Cyrillic a
        ("https://codeberg.org/dnkl/f\u043e\u043et", None),  # Cyrillic o
        ("https://sr.ht/kennylevinsen/wlsunset", None),  # sr.ht owners start with "~"
        ("https://a.b.sr.ht/~x/y", None),
        ("https://conduit.rs", None),
        ("https://arti.torproject.org", None),
        (42, None),
    ],
)  # fmt: skip
def test_forge_address_takes_only_a_plain_https_project_on_a_known_forge(address, cleaned):
    assert forge_home.forge_address(address) == cleaned


def test_every_character_an_address_may_have_needs_no_escaping():
    allowed = [chr(code) for code in range(0x110000) if forge_home.SAFE.fullmatch(chr(code))]
    assert len(allowed) == 26 + 26 + 10 + 6  # letters, digits and . : / _ ~ -
    for char in allowed:
        assert safe_text.cell(char) == safe_text.free_text(char) == char


def _repo(name: str, description: str, homepage: str, archived: bool = False) -> Candidate:
    return factories.candidate(name, description=description, homepage=homepage, archived=archived)


def test_home_needs_an_archived_or_mirror_repository_with_a_forge_homepage():
    authenticator = _repo(
        "bilelmoussaoui/Authenticator", "2FA code generator for GNOME",
        "https://gitlab.gnome.org/World/Authenticator", archived=True,
    )  # fmt: skip
    copy = _repo("DanteAlighierin/foot", "27.8.26 Unofficial Mirror: A fast terminal",
                 "https://codeberg.org/dnkl/foot/")  # fmt: skip
    active = _repo("rncbc/qpwgraph", "A PipeWire Graph Qt GUI Interface",
                   "https://gitlab.freedesktop.org/rncbc/qpwgraph")  # fmt: skip
    package = _repo("foot", "[mirror] terminal", "https://codeberg.org/dnkl/foot")
    assert forge_home.home(authenticator) == "https://gitlab.gnome.org/World/Authenticator"
    assert forge_home.notes(copy) == [
        "unofficial mirror",
        "lives at https://codeberg.org/dnkl/foot (its GitHub homepage, not checked)",
    ]
    assert forge_home.home(active) is None and forge_home.notes(active) == []
    assert forge_home.notes(package) == []  # a package row is no GitHub repository


def test_unresolved_names_are_listed_by_name_in_the_table_and_the_json():
    candidate = empty_candidate("o/a", "https://github.com/o/a")
    result = {
        "query": "q", "candidates": [candidate], "registry_matches": [], "sources_checked": [],
        "unavailable": {}, "unverified": [{"name": "x.example/", "url": "https://x.example"}],
        "unresolved_names": ["Cactus Comments"],
    }  # fmt: skip
    assert "(not checked; look one up: builtalready NAME): Cactus Comments" in render.table(
        result, []
    )
    assert json_view.build(result).get("unverified") == [
        {"name": "x.example/", "url": "https://x.example"},
        {"name": "Cactus Comments", "url": ""},
    ]
