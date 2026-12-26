"""The real command in a child process, `python -m builtalready "<need>"`, with the public services
faked: what a user or an agent gets on stdout, on stderr and as the exit code."""

import json

from tests.fake_web import FOUND, NEED


def test_a_need_prints_a_table_of_every_source_and_exits_0(command):
    ran = command(NEED)
    assert (ran.returncode, ran.stderr) == (0, ""), ran.stdout
    rows = [line for line in ran.stdout.splitlines() if line.startswith("| [")]
    assert all(any(name in row for row in rows) for name in FOUND.values()), ran.stdout
    assert "INCOMPLETE" not in ran.stdout and "Unavailable:" not in ran.stdout


def test_json_is_the_only_thing_on_stdout(command):
    ran = command(NEED, "--json")
    assert (ran.returncode, ran.stderr) == (0, ""), ran.stdout
    data = json.loads(ran.stdout)
    assert data["query"] == NEED and data["incomplete"] is False
    assert set(FOUND.values()) <= {candidate["name"] for candidate in data["candidates"]}


def test_a_required_source_that_fails_gives_exit_3_and_says_why(command):
    ran = command(NEED, down=("/search/repositories",))
    assert ran.returncode == 3, ran.stderr
    assert "INCOMPLETE" in ran.stdout.splitlines()[0] and "github-search" in ran.stdout
    assert FOUND["hn"] in ran.stdout  # the other sources' tools are shown all the same
    assert ran.stderr.strip() == (
        "builtalready: INCOMPLETE RESULT (exit 3); the first line of the result says why"
    )


def test_without_any_source_the_command_says_to_ignore_the_result(command):
    ran = command(NEED, down=("https://",))
    assert ran.returncode == 1
    assert "no source could be scanned; ignore this result" in ran.stderr
    assert "Traceback" not in ran.stderr and "(no candidates)" in ran.stdout


def test_with_json_the_message_names_the_field_with_the_reasons(command):
    ran = command(NEED, "--json", down=("/search/repositories",))
    assert ran.returncode == 3 and json.loads(ran.stdout)["incomplete_reasons"]
    assert "`incomplete_reasons` says why" in ran.stderr
