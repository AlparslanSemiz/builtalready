"""Words that must not leave the machine: the broad early check and the narrow last one."""

import unicodedata

import pytest

from builtalready.core.need import private_words

WORDS = ["Acme-Vault", "Şirket", "arc"]


@pytest.mark.parametrize(
    "text",
    [
        "our acmevault viewer",
        "ACME_VAULTS",
        "\uff41\uff43\uff4d\uff45 vault",
        unicodedata.normalize("NFD", "Şirket log"),
    ],
)
def test_every_way_to_write_a_word_is_found_in_the_need(text):
    assert private_words.first(WORDS, ["log viewer", text])


def test_a_need_without_the_words_is_free():
    assert private_words.first(WORDS, ["log viewer"]) == ""
    assert private_words.first([], ["anything"]) == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("q=acme-vault+viewer", True),
        ("acmeVaults viewer", True),
        (r'{"q": "\u015eirket logs"}', True),
        ("https://api.github.com/search/repositories?q=log+archived:false", False),  # not "arc"
        ("q=arc+diagram", True),
        ("Need: log\n<<<DATA a1>>>\nacme vault of a stranger\n<<<END a1>>>", False),
        ("Need: acme vault\n<<<DATA a1>>>\nx\n<<<END a1>>>", True),
    ],
)
def test_what_is_about_to_be_sent_is_read_word_by_word(text, expected):
    found = private_words.pattern(WORDS)
    assert found is not None and private_words.is_in(found, text) is expected
