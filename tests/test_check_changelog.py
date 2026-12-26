"""CI compares the released sections of the changelog with those of the base branch."""

import runpy
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / ".github" / "check_changelog.py"
BASE = "# Changelog\n\n## [0.1.0]\n- first\n\n[0.1.0]: https://example.com/a\n"


@pytest.mark.parametrize(
    ("changed", "exit_code"),
    [
        (BASE.replace("## [0.1.0]", "## [0.2.0]\n- second\n\n## [0.1.0]"), 0),
        (BASE.replace("example.com/a", "example.com/b"), 0),
        (BASE.replace("- first", "- first\n- slipped in by a merge"), 1),
    ],
)
def test_only_a_changed_released_section_fails(tmp_path, monkeypatch, changed, exit_code):
    (tmp_path / "base.md").write_text(BASE, encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(changed, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["check_changelog.py", "base.md"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stop.value.code == exit_code
