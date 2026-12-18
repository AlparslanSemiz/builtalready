"""Isolation of a model process from the outside. On Linux, bubblewrap wraps the whole `claude`
process, because Claude Code's own Bash sandbox does not cover its Read, Edit and Write tools.
The root file system is empty: only the `readable` paths are mounted read-only, the working
directory, an empty home and an empty `/tmp` are writable, and processes live in their own pid
namespace. The network is not filtered here: the built-in sandbox inside filters the domains of
Bash, and nftables restricts the outgoing traffic of the process. On macOS (only for the web
search run of builtalready) Seatbelt (`sandbox-exec`) gives the same contract: `mac_profile` builds
the profile and `mac_wrap` wraps the command."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from builtalready.infra.process import ProcessError, ProcessTimeout, run
from builtalready.infra.process_tree import find

Wrapper = Callable[[list[str], Path], list[str]]
VERSION = re.compile(r"bubblewrap (\d+)\.(\d+)\.(\d+)\s*")
VERSION_TIMEOUT = 10
BWRAP_ARGS = (
    "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try",
    "--die-with-parent", "--new-session", "--cap-drop", "ALL",
    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",  # noqa: S108  # the empty /tmp inside
)  # fmt: skip
# Merged `/usr` (Debian): the root links are set up again inside.
LINKS = [
    arg
    for name in ("bin", "lib", "lib64", "sbin")
    for arg in ("--symlink", f"usr/{name}", f"/{name}")
]


class SandboxError(RuntimeError):
    """The isolation cannot be set up (tool missing, version too old, unsuitable directory):
    the command does not run at all."""


@dataclass(frozen=True)
class Profile:
    """The `[linux]` section of `sandbox.toml`: absolute path of the tool, its minimum version
    and the read-only paths."""

    tool: str
    minimum: tuple[int, int, int]
    readable: tuple[str, ...]


def wrap(command: list[str], directory: Path, home: Path, profile: Profile) -> list[str]:
    """Command → wrapped command (pure; `wrapper` resolves the paths). `.git` is empty and
    read-only: an existing one is hidden and a new one cannot be created. If a path in
    `readable` is missing, bubblewrap does not start the command."""
    if not (directory.is_absolute() and home.is_absolute()) or home.is_relative_to(directory):
        raise SandboxError(
            "the working directory must be absolute and must not contain the home directory: "
            f"{directory}"
        )
    git = str(directory / ".git")
    return [
        profile.tool, *BWRAP_ARGS,
        *(arg for path in profile.readable for arg in ("--ro-bind", path, path)), *LINKS,
        "--tmpfs", str(home), "--bind", str(directory), str(directory),
        "--tmpfs", git, "--remount-ro", git, "--remount-ro", "/",
        "--chdir", str(directory), "--", *command,
    ]  # fmt: skip


def _resolve(path: Path) -> Path:
    """An absolute path with symlinks and `..` resolved. A relative or missing path raises
    `SandboxError`."""
    if not path.is_absolute():
        raise SandboxError(f"the path must be absolute: {path}")
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise SandboxError(f"could not resolve the path: {path}") from error


def check_version(profile: Profile) -> None:
    """Raise `SandboxError` if the tool is missing, does not run, has an unreadable version or
    is older than `profile.minimum`."""
    try:
        output = run([profile.tool, "--version"], timeout=VERSION_TIMEOUT)
    except (OSError, ProcessError, ProcessTimeout) as error:
        raise SandboxError(f"the sandbox tool does not run: {profile.tool}") from error
    version = VERSION.fullmatch(output)
    if version is None or tuple(map(int, version.groups())) < profile.minimum:
        raise SandboxError(
            f"the sandbox tool reports {output.strip()!r}; version {profile.minimum} or newer "
            "is needed"
        )


def wrapper(settings: dict, home: str) -> Wrapper | None:
    """The wrapper from the `[linux]` settings; None only if `on = false` (the run is then
    unwrapped)."""
    if settings["on"] is False:
        return None
    version = VERSION.fullmatch(f"bubblewrap {settings['min_version']}")
    if settings["on"] is not True or version is None:
        raise SandboxError("cannot read the `[linux]` sandbox settings (`on`, `min_version`)")
    minimum = (int(version[1]), int(version[2]), int(version[3]))
    profile = Profile(settings["tool"], minimum, tuple(settings["readable"]))
    check_version(profile)
    return lambda command, directory: wrap(
        command, _resolve(directory), _resolve(Path(home)), profile
    )


# macOS: Seatbelt. Everything is denied; the rules below and the `[macos]` settings only open
# things up (the last matching rule wins).
SBPL_BASE = (
    "(version 1)", "(deny default)", "(allow process-fork)", "(allow sysctl-read)",
    "(allow signal (target same-sandbox))", '(allow file-write-data (literal "/dev/null"))',
)  # fmt: skip
ROOT_LINKS = ("/etc", "/var")  # links to `/private`: `stat` only, so that paths resolve
KEYCHAIN = Path("Library/Keychains/login.keychain-db")  # relative to home; the CLI's own login
PROBE_PROFILE = "(version 1)(allow default)"  # checks that `sandbox-exec` runs at all


@dataclass(frozen=True)
class MacProfile:
    """The `[macos]` section of `sandbox.toml`: the tool, read-only paths, helper executables,
    mach services, local sockets and the single remote port."""

    tool: str
    readable: tuple[str, ...]
    executables: tuple[str, ...]
    mach: tuple[str, ...]
    sockets: tuple[str, ...]
    port: int


def _sbpl(kind: str, paths: tuple[str, ...]) -> str:
    """`(kind "path") …`. A value with a quote, a backslash or a line break stays out of the
    profile."""
    if any(char in path for path in paths for char in '"\\\n'):
        raise SandboxError(f"character not allowed in the profile: {paths}")
    return " ".join(f'({kind} "{path}")' for path in paths)


def _keychain_side_files(home: Path) -> str:
    """The side files of a keychain write: the lock (`.fl<hex>`) and the temporary copy of an
    atomic save (`login.keychain-db.sb-…`). Only these name patterns match; any character of the
    path other than a letter, a digit or `/_-` is matched literally (`[.]`)."""
    path = str(home / KEYCHAIN.parent)
    if any(char in path for char in '"\\\n[]^'):
        raise SandboxError(f"character not allowed in the profile: {path}")
    pattern = "".join(char if char.isalnum() or char in "/_-" else f"[{char}]" for char in path)
    return f'(regex #"^{pattern}/([.]fl[0-9A-F]+|login[.]keychain-db[.]sb-[0-9A-Za-z-]+)$")'


def mac_profile(profile: MacProfile, binary: Path, directory: Path, home: Path) -> str:
    """The Seatbelt profile (pure). Read: system paths, `binary`, the run directory and the
    keychain in the home directory. Write: the run directory and the keychain (a renewed login).
    Execute: `binary` and the helpers. Network: only `port` (localhost excluded) and the name
    resolver socket. The parents of the paths get `stat` only."""
    executables, keychain = (str(binary), *profile.executables), str(home / KEYCHAIN)
    readable, writable = (*profile.readable, *executables), (str(directory), keychain)
    parents = {str(parent) for path in (*readable, *writable) for parent in Path(path).parents}
    stat_only = tuple(sorted(parents | set(ROOT_LINKS)))
    outbound = f'(remote tcp "*:{profile.port}") {_sbpl("literal", profile.sockets)}'
    writing = f"{_sbpl('subpath', writable)} {_keychain_side_files(home)}"
    return "\n".join(
        [
            *SBPL_BASE,
            f"(allow process-exec {_sbpl('literal', executables)})",
            f'(allow file-read* (literal "/") {_sbpl("subpath", readable)})',
            f"(allow file-read-metadata {_sbpl('literal', stat_only)})",
            f"(allow file-read* file-write* {writing})",
            f"(allow mach-lookup {_sbpl('global-name', profile.mach)})",
            f"(allow network-outbound {outbound})",
            '(deny network-outbound (remote ip "localhost:*"))',
        ]
    )


def mac_wrap(command: list[str], directory: Path, home: Path, profile: MacProfile) -> list[str]:
    """Command (its first item is the resolved binary) → wrapped command (pure). The CLI's home
    is the run directory: its state files appear there and go away with the run. Of the real
    home only the keychain is visible."""
    if (
        not directory.is_absolute()
        or directory.is_relative_to(home)
        or home.is_relative_to(directory)
    ):
        raise SandboxError(
            f"the working directory must be absolute and outside the home directory: {directory}"
        )
    text = mac_profile(profile, Path(command[0]), directory, home)
    assignments = [f"{name}={directory}" for name in ("HOME", "TMPDIR", "CLAUDE_CODE_TMPDIR")]
    return ["/usr/bin/env", *assignments, profile.tool, "-p", text, *command]


def _mac_home(directory: Path, home: Path) -> None:
    """The home of the run: only a link to the real keychain (the CLI finds its login in the
    official way, through `security`)."""
    link = directory / KEYCHAIN
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.is_symlink():
        link.symlink_to(home / KEYCHAIN)


def mac_wrapper(settings: dict, home: str) -> Wrapper | None:
    """The wrapper from the `[macos]` settings; None only if `on = false`. If the tool does not
    run, or the binary or keychain is missing, `SandboxError` (the command does not run)."""
    if settings["on"] is False:
        return None
    if settings["on"] is not True or not isinstance(settings["port"], int):
        raise SandboxError("cannot read the `[macos]` sandbox settings (`on`, `port`)")
    profile = MacProfile(
        settings["tool"],
        tuple(settings["readable"]),
        tuple(settings["executable"]),
        tuple(settings["mach"]),
        tuple(settings["sockets"]),
        settings["port"],
    )
    try:
        run([profile.tool, "-p", PROBE_PROFILE, "/usr/bin/true"], timeout=VERSION_TIMEOUT)
    except (OSError, ProcessError, ProcessTimeout) as error:
        raise SandboxError(f"the sandbox tool does not run: {profile.tool}") from error

    def wrap_command(command: list[str], directory: Path) -> list[str]:
        real_home = _resolve(Path(home))
        binary = _resolve(Path(find(command[0]) or command[0]))
        if not (real_home / KEYCHAIN).is_file():
            raise SandboxError(f"no keychain: {real_home / KEYCHAIN}")
        run_dir = _resolve(directory)
        wrapped = mac_wrap([str(binary), *command[1:]], run_dir, real_home, profile)
        _mac_home(run_dir, real_home)
        return wrapped

    return wrap_command
