"""How a failure is worded, and how to find the place where it happened."""

import pytest

from builtalready.infra import errors
from builtalready.infra.net import Unavailable


@pytest.mark.parametrize(
    ("error", "note"),
    [
        (Unavailable("HTTP Error 503"), "HTTP Error 503"),
        (KeyError("package"), "unexpected response format: no 'package'"),
        (TypeError("not a list"), "unexpected response format (TypeError: not a list)"),
        (ZeroDivisionError("secret"), "internal error: ZeroDivisionError"),
    ],
)
def test_a_note_says_what_kind_of_failure_it_was(error, note):
    assert errors.reason_of(error) == note


def test_the_debug_variable_shows_the_place(monkeypatch, capsys):
    def note_of_a_failure():
        try:
            {}["package"]
        except KeyError as error:
            errors.reason_of(error)
        return capsys.readouterr().err

    assert note_of_a_failure() == ""
    monkeypatch.setenv("BUILTALREADY_DEBUG", "1")
    assert "in note_of_a_failure" in note_of_a_failure()
