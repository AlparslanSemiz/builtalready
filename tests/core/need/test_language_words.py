"""Does a word of the need name a programming language? A wrong filter hides every right tool, a
missing one only leaves the list a little wider, so a doubtful word is no filter."""

import pytest

from builtalready.core.need import language_words, search_terms
from builtalready.infra.files import read_toml

DICTIONARY = read_toml("dictionary.toml")

LANGUAGE = [
    # go: after in, for, using, with
    ("rename files in go", "go"),
    ("sqlite migrations for go", "go"),
    ("http client using go that retries", "go"),
    # go: before a thing made of code
    ("a small go package that parses dates", "go"),
    ("json to go struct", "go"),
    # go: first in the need, or in a bare list of words
    ("go linter", "go"),
    ("go linter that finds unused code", "go"),
    ("http router go", "go"),
    ("fast go json parser", "go"),
    ("go", "go"),
    # go: written as a name
    ("I need a fast Go linter that finds unused code", "go"),
    ("Port my scripts to Go", "go"),
    ("go back to the last folder, written in golang", "go"),
    # node
    ("http client for node", "javascript"),
    ("retry requests in node, with backoff", "javascript"),
    ("node package that reads csv", "javascript"),
    ("which Node framework has typed routes?", "javascript"),
    ("kubernetes client for node.js", "javascript"),
    # hardly ever anything else in a need for software
    ("async rust web framework", "rust"),
    ("a formatter that handles rust", "rust"),
    ("ruby type annotations", "ruby"),
    ("python retry backoff", "python"),
]
NO_LANGUAGE = [
    # excluded by the need
    "a wiki without java",
    "static site generator, not in ruby",
    "build tool without the node runtime",
    # go, the verb
    "jump to a directory and go back",
    "Go back to the last directory",
    "go to definition in the editor",
    "go through all logs and find errors",
    "a tool to go from json to yaml",
    "make my tests go faster",
    "rename many files in one go",
    "take notes on the go",
    "see where the disk space of my server will go",
    "ready to go docker compose templates",
    "json to go converter",  # in doubt
    # go, the board game
    "go board game with sgf files",
    "play the go game online",
    # node, a part of a graph or of a cluster
    "node graph editor",
    "drain a kubernetes node",
    "alert for node failures",
    "a Kubernetes Node autoscaler",
    "linter without node",
    # rust and ruby
    "detect rust and corrosion in photos of steel",
    "ruby text with furigana",
    # words that are no filter at all: too many other meanings
    "swift alternative to rsync",
    "dart board score keeper",
    "shell history search",
    "a crystal clear audio recorder",
    "convert c headers",
    "r markdown viewer",
]


@pytest.mark.parametrize(("need", "language"), LANGUAGE)
def test_a_language_becomes_the_filter(need, language):
    assert search_terms.parse_terms(need, DICTIONARY)[1] == language


@pytest.mark.parametrize("need", NO_LANGUAGE)
def test_an_ordinary_word_is_no_filter(need):
    assert search_terms.parse_terms(need, DICTIONARY)[1] is None


@pytest.mark.parametrize(
    ("need", "terms"),
    [
        ("jump to a directory and go back", ["jump", "directory", "back"]),  # a verb says nothing
        ("json to go converter", ["json", "go", "converter"]),  # in doubt the word is searched
        ("drain a kubernetes node", ["drain", "kubernetes", "node"]),
        ("http router go", ["http", "router"]),  # the filter says it already
    ],
)
def test_a_word_that_is_no_filter_is_searched_unless_it_is_a_verb(need, terms):
    assert search_terms.parse_terms(need, DICTIONARY)[0] == terms


def test_a_negation_after_the_language_excludes_it_too():
    need = "sql migration java gerektirmesin"  # Turkish: must not need Java
    assert search_terms.parse_terms(need, DICTIONARY)[1] is None


def test_a_verb_before_the_language_does_not_take_its_place():
    assert search_terms.parse_terms("go through python files", DICTIONARY)[1] == "python"


@pytest.mark.parametrize(
    ("need", "expected"),
    [
        ("self-hosted feature flag service with a Go SDK", True),
        ("flag service with SDKs, and a Go client", True),
        ("Go SDK for Stripe", False),
        ("http client in Go", False),
    ],
)
def test_the_language_of_a_client_is_not_the_one_of_the_tool(need, expected):
    assert language_words.is_of_a_client(need, "go") is expected
