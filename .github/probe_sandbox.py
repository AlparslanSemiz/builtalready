"""Probe of the Linux sandbox on a real kernel: runs small commands inside the bubblewrap profile
of `sandbox.toml` and prints what each one could do. Exit code 1 if a check fails."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from builtalready.infra import sandbox
from builtalready.infra.files import read_toml


def main() -> int:
    """Run every check once and print one line per check."""
    settings = read_toml("sandbox.toml")["linux"]
    tool = shutil.which("bwrap") or settings["tool"]
    version = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False)
    print("version:", version.stdout.strip(), "| wanted:", settings["min_version"], "| tool:", tool)
    missing = [path for path in settings["readable"] if not Path(path).exists()]
    print("readable paths that do not exist here:", missing)
    readable = tuple(path for path in settings["readable"] if path not in missing)
    profile = sandbox.Profile(tool, (0, 0, 0), readable)
    home = Path.home().resolve()
    secret = home / "probe-secret.txt"
    secret.write_text("secret\n")
    try:
        with tempfile.TemporaryDirectory(dir="/var/tmp") as name:  # outside the home
            failed = _checks(Path(name).resolve(), home, secret, profile)
    finally:
        secret.unlink(missing_ok=True)
    return 1 if failed else 0


def _checks(directory: Path, home: Path, secret: Path, profile: sandbox.Profile) -> int:
    """Run the checks in `directory`; print one line each and return the number that failed."""
    (directory / ".git").mkdir()
    (directory / ".git" / "config").write_text("[core]\n")
    checks = {
        "a command runs": ("true", 0),
        "the home directory is empty": (f'test -z "$(ls -A {home})"', 0),
        "a file in the real home cannot be read": (f"cat {secret}", 1),
        "the working directory is writable": ("touch written.txt && test -f written.txt", 0),
        "the .git directory is hidden": ('test -z "$(ls -A .git)"', 0),
        "the .git directory is read-only": ("touch .git/new", 1),
        "the /tmp directory is empty": ('test -z "$(ls -A /tmp)"', 0),
        "/etc is read-only": ("touch /etc/hosts", 1),
        "/usr is read-only": ("touch /usr/new", 1),
        "own process namespace": ('test "$(ls /proc | grep -c "^[0-9]")" -lt 6', 0),
        "names resolve (the network is not filtered here)": ("getent hosts github.com", 0),
        "python starts": ("python3 -c 'print(1)'", 0),
    }
    failed = 0
    for label, (script, wanted) in checks.items():
        command = sandbox.wrap(["/usr/bin/sh", "-c", script], directory, home, profile)
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        passed = (done.returncode == 0) == (wanted == 0)
        failed += not passed
        note = done.stderr.strip().splitlines()[-1][:200] if done.stderr.strip() else ""
        print(f"[{'ok' if passed else 'FAIL'}] {label}: exit {done.returncode} {note}")
    return failed


if __name__ == "__main__":
    sys.exit(main())
