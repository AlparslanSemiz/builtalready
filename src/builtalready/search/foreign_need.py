"""A need in another language that no model answers: the sources scan only its English words
(`core.english_words`, counted in the catalog by `sources.word_counts`). The need stays the
query, your registry is matched with the need as written, and the result stays incomplete with a
reason that names the words. An English need, a caller's spec, a model that answers, no catalog
or too few English words leave the search as it was."""

from collections.abc import Callable
from typing import Any, NamedTuple

from builtalready.core import english_words, query_conditions
from builtalready.llm import expansion
from builtalready.search import registry_match
from builtalready.sources import registry, remote_search, word_counts

NON_ENGLISH_WARNING = (
    "a non-English query is weak without a model, ask in English (the model is off or unavailable)"
)
ENGLISH_WORDS_WARNING = (
    "a non-English query without a model: the sources searched only its English words ({words});"
    " ask in English or turn on a model"
)
WEB_NOTE = "; the web search had the whole need"
Result = dict[str, Any]


def words_for(query: str, plan: expansion.ModelPlan) -> list[str]:
    """The English words to scan instead of the need; empty when the need is scanned as it is."""
    if plan.given is not None or not query_conditions.is_non_english(query):
        return []
    filler = remote_search.dictionary()["filler"]
    return english_words.english_words(query, word_counts.literal_counts, filler)


class Need(NamedTuple):
    """What the scan of the English words needs: the scan of one text, the registry, the need
    as written and its English words."""

    single: Callable[[str], Result]
    data: registry.Registry
    query: str
    words: list[str]


def scan(need: Need) -> Result:
    """Scan only the English words; the need stays the query and matches the registry, and
    `searched_text` says what the sources got."""
    searched = " ".join(need.words)
    return need.single(searched) | {
        "query": need.query,
        "searched_text": searched,
        "registry_matches": registry_match.find_in_registry(need.data, need.query),
    }


def reason(result: Result) -> str:
    """The reason of a non-English need without a model; it names the English words scanned."""
    if not (searched := result.get("searched_text")):
        return NON_ENGLISH_WARNING
    web = WEB_NOTE if (result.get("web") or {}).get("family") else ""
    return ENGLISH_WORDS_WARNING.format(words=", ".join(searched.split())) + web
