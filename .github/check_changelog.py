"""The released sections of CHANGELOG.md are unchanged in a pull request.

`check_changelog.py <CHANGELOG.md of the base branch>`: the base's text from its first released
section to the end must be the end of the pull request's CHANGELOG.md. New entries go under
"Unreleased"; a release adds its section above the others. A merge of the base branch can put an
entry into a released section without any conflict: that is what this check finds. The link
addresses at the end of the file are not compared: every release adds one."""

import re
import sys
from pathlib import Path

RELEASED = re.compile(r"(?m)^## \[\d")
LINK = re.compile(r"(?m)^\[[^\]]+\]: https://\S+\n?")


def sections(path: Path) -> str:
    """The text of the changelog without its link addresses."""
    return LINK.sub("", path.read_text(encoding="utf-8")).rstrip()


def main() -> int:
    """Exit code 1 with a message if a released section differs from the base branch."""
    base = sections(Path(sys.argv[1]))
    first = RELEASED.search(base)
    if first is None:
        return 0
    if sections(Path("CHANGELOG.md")).endswith(base[first.start() :]):
        return 0
    print("CHANGELOG.md: a released section was changed; new entries belong under [Unreleased]")
    return 1


if __name__ == "__main__":
    sys.exit(main())
