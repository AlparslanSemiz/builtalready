"""Which terms and search variants a need becomes (pure)."""

import pytest

from builtalready.core import word_match
from builtalready.core.need import search_terms
from builtalready.core.selection import ranking
from builtalready.infra.files import read_toml

DICTIONARY = {
    "filler": ["to", "a", "tool"],
    "languages": {"python": "python"},
    "synonyms": {"scanner": ["scanning"], "pr": ["pull request"]},
}


def test_variants_have_language_filter_synonyms_topics_and_a_limit():
    assert search_terms.variants("secret scanner", DICTIONARY) == [
        ("secret scanner", None),
        ("secret scanning", None),
        ("secret scanner in:name,description,readme", "stars"),  # README too, for two terms
        ("topic:secret-scanner", "stars"),
        ("secret scanner", "stars"),
        ("topic:secret", "stars"),
        ("topic:scanner", "stars"),
    ]
    endpoint = search_terms.variants("issue to pr agent python", DICTIONARY)
    assert endpoint[:2] == [
        ("issue pr agent language:python", None),
        ("issue pull request agent language:python", None),
    ]
    assert ("issue agent language:python", "stars") in endpoint  # every pair for three terms
    assert len(search_terms.variants("a b c d e f g h", DICTIONARY, most=4)) == 4
    long = search_terms.variants("record terminal sessions share", DICTIONARY)
    assert ("record terminal sessions share", None) in long  # all terms as they are
    assert ("record terminal session share", None) in long  # singular when there is no synonym
    assert ("terminal session", "stars") in long  # the singular form in pairs too
    assert search_terms.variants("a tool to", DICTIONARY) == []


def test_long_sentence_drops_filler_and_puts_neighbor_pairs_first():
    """A natural sentence: filler drops (also in singular form: checks → check); with more than
    four terms all terms are not searched together (AND matches nothing) and neighbor pairs come
    first."""
    dictionary = DICTIONARY | {
        "filler": ["is", "there", "an", "existing", "tool", "that", "check", "in", "a", "my"]
    }
    sentence = "Is there an existing tool that checks known vulnerabilities in a container image?"
    assert search_terms.parse_terms(sentence, dictionary)[0] == [
        "known",
        "vulnerabilities",
        "container",
        "image",
    ]
    long = search_terms.variants(sentence.replace("image", "image layers my searches"), dictionary)
    assert [q for q, _ in long[:4]] == [  # long sentence: originals of all neighbor pairs first
        "known vulnerabilities",
        "vulnerabilities container",
        "container image",
        "image layers",
    ]
    assert len(long) == 8 and all(" " in q and "in:" not in q for q, _ in long)  # pairs only


def test_pairs_search_the_original_form_of_names():
    """A name ending in s (kubernetes, postgres, jenkins) is broken by the singular, so the
    original form is searched too."""
    for query, pair in [
        ("kubernetes development loop", "kubernetes development"),
        ("postgres backup", "postgres backup"),
        ("jenkins pipeline linter", "jenkins pipeline"),
    ]:
        assert (pair, "stars") in search_terms.variants(query, DICTIONARY), query
    assert (
        search_terms.singular("searches") == "search"
        and search_terms.singular("process") == "process"
    )


def test_rough_root_does_not_get_too_short():
    """A root has at least four letters (five when y drops) and "ss" is not a plural, so there
    are no false matches."""
    for phrase, text in [
        ("string", "streaming api"),
        ("water", "watch files"),
        ("class", "clash royale"),
        ("proxy", "proximity sensor"),
    ]:
        assert word_match.matched([phrase], text) == 0, phrase
    assert word_match.matched(["merges"], "merge github prs") == 1


@pytest.mark.parametrize(
    ("query", "terms"),
    [
        ("open source Calendly alternative", ["calendly", "alternative"]),
        ("weekly anomaly detection with plotly", ["weekly", "anomaly", "detection", "plotly"]),
        ("automatically and quickly rename files, fully offline", ["rename", "files", "offline"]),
        ("a command line tool to send e-mails", ["cli", "send", "emails"]),
        ("self hosted, open-source, self-hostable wiki", ["self-hosted", "wiki"]),
    ],
)
def test_names_are_no_adverbs_and_phrases_are_one_term(query, terms):
    """Queries of real agents: "Calendly" was dropped as an adverb, and "open source" as two words
    brought the most starred repositories of GitHub."""
    dictionary = read_toml("dictionary.toml")
    assert search_terms.parse_terms(query, dictionary)[0] == terms


def test_a_hyphen_in_the_query_matches_text_with_and_without_it():
    groups = search_terms.term_groups("self-hosted wiki", read_toml("dictionary.toml"))
    for text in ("a self-hosted wiki", "Self hosted wiki", "wiki selfhosted"):
        assert ranking.relevance({"name": "o/a", "text": text}, groups) == 1


def test_turkish_capital_dotted_i_does_not_break_search_terms():
    """'\u0130zmir' does not become 'zmir' (the U+0307 that lower() adds is dropped); I does not
    become dotless (API, CLI stay)."""
    dictionary = {"filler": [], "languages": {}, "synonyms": {}}
    assert search_terms.parse_terms("İzmir hava DURUMU CLI API", dictionary)[0] == [
        "izmir",
        "hava",
        "durumu",
        "cli",
        "api",
    ]
    assert word_match.words("İSTANBUL trafik") == ["istanbul", "trafik"]
    assert word_match.matched(["izmir"], "İzmir weather station") == 1


def test_singular_leaves_words_of_four_letters_or_less():
    words = ("apis", "logs", "bus", "tools")
    assert [search_terms.singular(s) for s in words] == ["apis", "logs", "bus", "tool"]


def test_a_choice_of_languages_is_no_filter():
    dictionary = {"filler": ["in"], "languages": {"rust": "rust", "python": "python"}}
    for need in ("speech to text in Rust or C++", "speech to text in Python/Rust"):
        terms, language = search_terms.parse_terms(need, dictionary)
        assert language is None and "rust" not in terms and "c" not in terms
    assert search_terms.parse_terms("speech in Rust", dictionary)[1] == "rust"
