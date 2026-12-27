"""From a need to search terms (pure): the words worth searching for, a language filter, the
synonyms of each word, and the variants of the need for GitHub's repository search.

The dictionary of filler words, languages and synonyms is `data/dictionary.toml`; a model can add
better queries later (`llm.expansion`)."""

import itertools
import re
from collections.abc import Sequence
from typing import Any

from builtalready.core.need import language_filter, language_words
from builtalready.core.word_match import small

Dictionary = dict[str, Any]  # `data/dictionary.toml`: filler, languages, synonyms, ...
Groups = Sequence[set[str]]  # one {term, synonyms} set per search term (`term_groups`)

# Adverbs say how, not what. Only safe endings: a rule for every -ly dropped calendly, plotly,
# anomaly, assembly and weekly from the search.
ADVERB = re.compile(
    r"\w{3,}ally|\w+(?:ively|ously|ently|antly|ably|ibly|edly|ingly|fully|lessly|ately|etely|ectly|"
    r"actly|ickly|urely|afely|arely)|"
    r"fully|easily|readily|heavily|really|mostly|nearly|only|simply|properly|remotely|early|likely"
)


def _without_choice(text: str, dictionary: Dictionary) -> tuple[str, bool]:
    """The text without a choice of languages ("in Rust or C++"), and whether it had one: then no
    language is a filter, and a tool in either is as good."""
    names = "|".join(map(re.escape, [*dictionary["languages"], "c++", "c#", "c"]))
    one = rf"(?<![\w-])(?:{names})(?![\w+#-])"
    choice = rf"{one}(?:\s*(?:,|/|\bor\b|\band\b|\boder\b|\bveya\b)\s*{one})+"
    rest, found = re.subn(choice, " ", text)
    return rest, bool(found)


def parse_terms(query: str, dictionary: Dictionary) -> tuple[list[str], str | None]:
    """Return the words to search for and a language filter. Filler words and adverbs are dropped,
    phrases are written as one word ("command line" → cli; "open source" → nothing). The first
    word that names a language becomes the filter (`language_words.sense`); a word such as "go"
    that means something else is searched for, unless it is a verb or excluded."""
    terms, language, filler = [], None, set(dictionary["filler"])
    names = language_words.written_as_names(query)
    text = small(query)
    for phrase, word in dictionary.get("phrases", {}).items():
        text = re.sub(rf"\b{re.escape(phrase)}\b", word, text)
    text, is_choice = _without_choice(text, dictionary)
    words = re.findall(r"[\w-]+", text)
    for place, word in enumerate(words):
        is_known = word in dictionary["languages"]
        sense = language_words.sense(words, place, names) if is_known else "word"
        if sense == "language" and language is None and not is_choice:
            language = dictionary["languages"][word]
            continue
        says_nothing = {word, singular(word)} & filler or ADVERB.fullmatch(word) or sense == "verb"
        if not says_nothing and word not in terms:
            terms.append(word)
    return terms, language


README = " in:name,description,readme"  # README intros are read for what this variant finds
LONG = 4  # with more terms, all terms together (AND) almost never match: pairs only


def singular(word: str) -> str:
    """Return a rough singular, because GitHub search does not match plurals (sessions ≠
    session): ies → y; ches, shes, xes and sses lose "es"; otherwise "s" is dropped."""
    if len(word) <= 4 or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    plural_es = word.endswith(("ches", "shes", "xes", "sses"))
    return word[:-2] if plural_es else word.removesuffix("s")


def variants(
    query: str, dictionary: Dictionary, most: int = 8, strong: Sequence[tuple[str, str]] = ()
) -> list[tuple[str, str | None]]:
    """Return up to `most` (query, sort) variants for GitHub repository search, in order: all
    terms; synonyms (else singular); all terms in READMEs too, by stars (an established tool whose
    description lacks a term); a joined topic for 2-3 terms (`topic:a-b-c`); every pair
    (`_term_pairs`); single topics for 2 terms. Over `LONG` terms the first three go (AND matches
    nothing) and `strong` catalog pairs lead. Topics and pairs sort by stars. Every variant gets
    the language filter (`language_filter`); repeats drop."""
    terms, language = parse_terms(query, dictionary)
    if not terms:
        return []
    searches: list[tuple[str, str | None]] = []
    if len(terms) <= LONG:
        synonym_terms = [dictionary["synonyms"].get(term, [singular(term)])[0] for term in terms]
        searches += [
            (" ".join(terms), None),
            (" ".join(synonym_terms), None),
            (" ".join(terms) + README, "stars"),
        ]
    if len(terms) in (2, 3):
        searches += [(f"topic:{'-'.join(terms)}", "stars")]
    searches += [(" ".join(pair), "stars") for pair in _term_pairs(terms, strong[: most // 2])]
    if len(terms) == 2:
        searches += [(f"topic:{term}", "stars") for term in terms]
    qualifier = language_filter.github_qualifier(language)
    return list(dict.fromkeys((text + qualifier, sort) for text, sort in searches))[:most]


def _term_pairs(terms: list[str], strong: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return every pair of terms, as written and in the singular (GitHub does not match plurals).

    Neighbors come first: a noun phrase (container image). The original form comes first
    (kubernetes and postgres are names). In a short query both forms of each pair sit together. In
    a long sentence the `strong` pairs lead, then the originals of all neighbor pairs, so the
    limit of variants is spent on coverage."""
    singulars = [singular(term) for term in terms]
    positions = sorted(
        itertools.combinations(range(len(terms)), 2), key=lambda couple: couple[1] - couple[0]
    )
    original = [(terms[i], terms[j]) for i, j in positions]
    singles = [(singulars[i], singulars[j]) for i, j in positions]
    if len(terms) > LONG:
        return [*strong, *original, *singles]
    return [pair for both_forms in zip(original, singles, strict=True) for pair in both_forms]


def fit_within(words: Sequence[str], most: int) -> str:
    """Join words with spaces, in order, as long as the text stays within `most` characters."""
    text = ""
    for word in words:
        if len(f"{text} {word}".strip()) > most:
            break
        text = f"{text} {word}".strip()
    return text or "".join(words[:1])[:most]


def term_groups(query: str, dictionary: Dictionary) -> list[set[str]]:
    """Return {term, synonyms} for each search term (used to measure relevance)."""
    terms, _ = parse_terms(query, dictionary)
    return [{term, *dictionary["synonyms"].get(term, [])} for term in terms]
