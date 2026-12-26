"""Prebuilt data files: the data release of builtalready, each file pinned by its SHA-256.

The files never change; a new dump would get a new release. What they hold and under which license
is in docs/data-sources.md."""

import hashlib
import pathlib
from typing import NamedTuple

from builtalready.infra import errors, github_cli
from builtalready.infra.net import fetch_bytes
from builtalready.infra.process import ProcessError, ProcessTimeout

REPOSITORY = "AlparslanSemiz/builtalready"
RELEASE = "data-2026-10-22"
SIZE_MAX = 400 << 20  # bytes of a download
TIMEOUT = 3600  # seconds for a download with `gh`


class File(NamedTuple):
    """A published file: name, SHA-256 and size in MB."""

    name: str
    sha256: str
    megabytes: int


REPOSITORIES = File(
    "repositories.tsv.gz", "17d8e4b3dc8a70decd83a35077ca801bbd89207bf79ecf9ccd3cf2480ead15ae", 98
)
EMBEDDINGS = File(
    "embeddings-en.tar.gz", "32833c668464cee45fda30283cb59a331724f6d2234bd44ec4681b27597be33b", 228
)


def fetch(file: File, target: pathlib.Path) -> None:
    """Download the file to `target` and check it. `Unavailable` if it cannot be had; a file that is
    not the published one is deleted and ends the run."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    print(f"builtalready: downloading {file.name} ({file.megabytes} MB)", flush=True)
    _download(file.name, temp)
    with temp.open("rb") as content:
        digest = hashlib.file_digest(content, "sha256").hexdigest()
    if digest != file.sha256:
        temp.unlink()
        errors.stop(f"the downloaded {file.name} is not the published file (SHA-256 differs)")
    temp.replace(target)


def _download(name: str, target: pathlib.Path) -> None:
    """With `gh` if it is logged in (it can also read a private copy), else over HTTPS."""
    command = ["release", "download", RELEASE, "--repo", REPOSITORY, "--pattern", name]
    if github_cli.is_installed():
        try:
            github_cli.gh(*command, "--clobber", "--output", str(target), timeout=TIMEOUT)
        except (ProcessError, ProcessTimeout, OSError):
            target.unlink(missing_ok=True)
        else:
            return
    url = f"https://github.com/{REPOSITORY}/releases/download/{RELEASE}/{name}"
    target.write_bytes(fetch_bytes(url, size_max=SIZE_MAX))
