"""The help, and the short answer to a wrong call: what is wrong first, with `--json` as JSON."""

import json
import subprocess
import sys

import pytest

from builtalready import __main__
from builtalready.cli import options
from builtalready.core.view.json_view import SCHEMA_VERSION
from builtalready.infra import errors
from tests.conftest import stops

QUERY = "markdown link checker"


@pytest.fixture(autouse=True)
def _json_off_afterwards(monkeypatch):
    monkeypatch.setitem(errors.AS_JSON, "on", False)


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ([QUERY, "--jsn"], "--jsn (did you mean --json?)"),
        ([QUERY, "--aera=game"], "(did you mean --area?)"),
        ([QUERY, "--zzz"], "unrecognized arguments: --zzz\n"),
        (["status", "--jsn"], "builtalready status: error: unrecognized arguments: --jsn (did"),
    ],
)
def test_an_unknown_option_names_the_close_one(argv, message, capsys):
    with stops(capsys, message) as said:
        __main__.main(argv)
    assert len(said["err"].splitlines()) == 2


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["", "--json"], "say what you need, for example"),
        (["x", "--json", "--in-house", "y"], "give a query or --in-house, not both"),
        ([QUERY, "--json", "--zzz"], "unrecognized arguments: --zzz"),
        ([QUERY, "--json", "--spec-json", "missing.json"], "cannot read --spec-json"),
        (["--json", "--in-house", "nosuch"], "no such in-house tool: nosuch"),
    ],
)
def test_with_json_an_error_is_one_object_on_stdout(argv, message, capsys):
    with pytest.raises(SystemExit) as exit_info:
        __main__.main(argv)
    output = capsys.readouterr()
    data = json.loads(output.out)
    assert exit_info.value.code == 2 and set(data) == {"schema_version", "error"}
    assert data["schema_version"] == SCHEMA_VERSION and data["error"]["code"] == "usage"
    assert message in data["error"]["message"]
    assert message in output.err.splitlines()[-1]  # the MCP server reads the last line


def test_a_failure_that_no_other_call_repairs_has_its_own_code(monkeypatch, capsys):
    def full(_argv):
        raise OSError("disk full")

    monkeypatch.setattr("builtalready.cli.setup.status", full)
    with pytest.raises(SystemExit):
        __main__.main(["status", "--json"])
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "failed"


def test_without_the_option_json_stdout_stays_empty(capsys):
    for argv in ([QUERY, "--zzz"], ["--zzz", "--", "--json"]):
        with pytest.raises(SystemExit):
            __main__.main(argv)
        assert not capsys.readouterr().out


def test_an_empty_call_says_what_to_type(capsys):
    with stops(capsys, 'builtalready "markdown link checker"') as said:
        __main__.main([])
    assert "builtalready setup" in said["err"] and "--help" in said["err"]
    assert len(said["err"].splitlines()) < 8


def test_the_main_help_has_commands_first_and_no_measurement_options():
    help_ = options.build_parser().format_help()
    order = [help_.index(part) for part in ("commands (", "\nsearch:", "\nconditions", "\noutput:")]
    assert order == sorted(order)
    measuring = ("--golden", "--exam", "--details", "--cache", "--fresh-model", "--index-only")
    assert not [option for option in measuring if option in help_]
    exam_help = options.exam_parser().format_help()
    assert all(option in exam_help for option in measuring if option != "--exam")


@pytest.mark.parametrize("option", ["--help", "--version"])
def test_help_and_version_load_neither_the_search_nor_the_exam(option):
    code = (
        "import sys\nfrom builtalready import __main__\n"
        f"try:\n    __main__.main([{option!r}])\nexcept SystemExit:\n    pass\n"
        "slow = {'jsonschema', 'http.client', 'builtalready.eval.exam', 'builtalready.cli.find'}\n"
        "print(sorted(slow & set(sys.modules)), file=sys.stderr)"
    )
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert ran.stderr.strip() == "[]" and "builtalready" in ran.stdout
