"""Need text parsing: matching only by GitHub link (no guessing by name), ambiguous binaries
drop, malformed untrusted input gives no candidate."""

import time

from builtalready.core.texts import recipe_text

SOURCES = """Package: tmux
Binary: tmux
Homepage: https://github.com/tmux/tmux

Package: shared
Binary: shared-bin, tmux
Vcs-Git: https://github.com/other/shared.git

Package: nameless
Binary: nameless
Homepage: https://example.org/nameless

Package: fake
Binary: fake
Homepage: https://github.com/sponsors/someone
"""
TRANSLATION = """Package: shared-bin
Description-md5: 0
Description-en: Common helper
 Long line one.
 .
 Long line two.

Package: nameless
Description-en: No GitHub link
"""


def test_github_name_accepts_only_valid_repositories():
    assert recipe_text.github_name("see https://GitHub.com/Tmux/Tmux.git#x") == "tmux/tmux"
    assert recipe_text.github_name("https://github.com/sponsors/someone") is None
    assert recipe_text.github_name("https://github.com/a/.git") is None
    assert recipe_text.github_name("https://github.com/../..") is None  # no path escape
    assert recipe_text.github_name(None) is None
    assert recipe_text.github_name(42) is None


def test_debian_binary_maps_only_by_link_and_drops_when_ambiguous():
    pair = recipe_text.pair_repos(SOURCES)
    # tmux maps to two repositories; nameless and fake have no valid link
    assert pair == {"shared-bin": "other/shared"}
    recipes = list(recipe_text.debian_recipes(TRANSLATION, pair))
    assert recipes == [("other/shared", "Common helper\nLong line one.\nLong line two.")]


def test_tldr_uses_the_link_first_else_an_unambiguous_name():
    page = "# fzf\n\n> Fuzzy finder.\n> More information: <https://github.com/junegunn/fzf>.\n\n"
    page += "- Start fzf on all files:\n\n`fzf`\n"
    link, text = recipe_text.tldr_page(page)
    assert link == "junegunn/fzf" and text.splitlines() == [
        "Fuzzy finder.",
        "Start fzf on all files",
    ]
    debian, brew = {"fzf": "a/fzf", "jq": "jqlang/jq"}, {"fzf": "b/fzf", "jq": "jqlang/jq"}
    assert recipe_text.tldr_repo("fzf", link, [debian, brew]) == "junegunn/fzf"
    assert recipe_text.tldr_repo("fzf", None, [debian, brew]) is None  # ambiguous: no guess
    assert recipe_text.tldr_repo("jq", None, [debian, brew]) == "jqlang/jq"
    assert recipe_text.tldr_repo("none", None, [debian, brew]) is None


def _cpu_time(row: int, runs: int = 1) -> float:
    """CPU time of one run, averaged over `runs` (the clock of Windows ticks every 15.6 ms)."""
    text = "Package: x\nDescription-en: short\n" + " line line line\n" * row
    start = time.process_time()
    for _ in range(runs):
        (p,) = recipe_text.paragraphs(text)
        assert p["Description-en"].count("\n") == row
    return (time.process_time() - start) / runs


def test_paragraph_continuation_lines_take_linear_time():
    """With quadratic joining, 10 times the lines take about 100 times as long; linear about 10
    times. CPU time and a ratio of two sizes, not wall time, so it holds under load."""
    small = min(_cpu_time(20_000, runs=10) for _ in range(3))
    assert min(_cpu_time(200_000) for _ in range(3)) < 30 * small + 0.05
