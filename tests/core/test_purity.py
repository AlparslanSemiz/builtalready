"""`core` has no files and no clock. The import rules in `pyproject.toml` cover modules; this covers
what needs no import, and the clock of `datetime`, which `core` imports for its types."""

import ast
from pathlib import Path

import builtalready.core

CORE = Path(builtalready.core.__file__).parent
FORBIDDEN = {"open", "input", "print", "now", "utcnow", "today"}


def _calls(source: str) -> set[str]:
    """The names of everything that is called: `open(...)`, `datetime.now()`."""
    called = [node.func for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
    return {
        name.id if isinstance(name, ast.Name) else name.attr
        for name in called
        if isinstance(name, ast.Name | ast.Attribute)
    }


def test_core_does_not_import_the_web_client():
    """`urllib.parse` is fine, and the import rules can only name `urllib` as a whole."""
    texts = {path.name: path.read_text(encoding="utf-8") for path in CORE.rglob("*.py")}
    assert [name for name, text in texts.items() if "urllib.request" in text] == []


def test_core_opens_no_file_and_reads_no_clock():
    assert _calls("open(p); datetime.now()") == {"open", "now"}
    found = {
        path.relative_to(CORE).as_posix(): sorted(calls)
        for path in CORE.rglob("*.py")
        if (calls := _calls(path.read_text(encoding="utf-8")) & FORBIDDEN)
    }
    assert found == {}
