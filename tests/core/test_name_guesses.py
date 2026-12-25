"""The model's names that no candidate stands for."""

from builtalready.core.selection import name_guesses


def test_a_name_without_a_candidate_is_kept_as_written_and_a_resolved_one_is_not():
    guesses = ["Cactus Comments", "remark42", "dnkl/foot", "Mailman", "cactus comments", "giscus"]
    guesses.append("String Manipulation")
    known = ["umputun/remark42", "foot", "giscus/giscus", "mailman/mailman"]
    known.append("krasa/StringManipulation")
    assert name_guesses.unresolved(guesses, known) == ["Cactus Comments"]


def test_names_are_bounded_and_plain():
    guesses = [f"tool{i}" for i in range(9)]
    assert name_guesses.unresolved(guesses, []) == ["tool0", "tool1", "tool2", "tool3", "tool4"]
    hostile = ["[x](https://evil.example)", "a\x1b]52;c;x\x07", "<b>", "x" * 61, "-flag", "a`b"]
    hostile += ["a\u202eb", "  Notepad++ ", "@biomejs/biome", "C#", "öğe"]
    assert name_guesses.unresolved(hostile, []) == ["Notepad++", "@biomejs/biome", "C#", "öğe"]


def test_same_repository_name_of_two_owners_is_two_names_and_a_trailing_slash_matches():
    assert name_guesses.unresolved(["alice/core", "bob/core"], []) == ["alice/core", "bob/core"]
    assert name_guesses.unresolved(["mytool"], ["example.org/mytool/"]) == []
