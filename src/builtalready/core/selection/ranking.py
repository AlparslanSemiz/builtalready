"""Query expansion and ranking (pure).

In this order: search terms and GitHub search variants, relevance (does a query term or synonym
appear in the candidate's text), fusion of ranked lists (RRF), the score and the demotion of dead
tools. The score is more than stars: relevance, each source's own ranking, how many sources found
the candidate, usage, recent maintenance, license and archive state.

Weights were chosen by measuring on the gold and development queries; both are now tuned sets, so
only unseen queries measure real accuracy. Weights are few and round to avoid overfitting."""

import itertools
import re
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

from builtalready.core.candidate import Candidate, TextRow
from builtalready.core.candidate_rows import fill
from builtalready.core.need import language_filter
from builtalready.core.quality import last_date, quality_notes
from builtalready.core.selection.usage_level import USAGE_WEIGHT, log_scale, usage
from builtalready.core.word_match import matched, small

Dictionary = dict[str, Any]  # `data/dictionary.toml`: filler, languages, synonyms, ...
Groups = Sequence[set[str]]  # one {term, synonyms} set per search term (`term_groups`)


# Adverbs say how, not what. Only safe endings: a rule for every -ly dropped calendly, plotly,
# anomaly, assembly and weekly from the search.
ADVERB = re.compile(
    r"\w{3,}ally|\w+(?:ively|ously|ently|antly|ably|ibly|edly|ingly|fully|lessly|ately|etely|ectly|"
    r"actly|ickly|urely|afely|arely)|"
    r"fully|easily|readily|heavily|really|mostly|nearly|only|simply|properly|remotely|early|likely"
)


def parse_terms(query: str, dictionary: Dictionary) -> tuple[list[str], str | None]:
    """Return the words to search for and a language filter. Filler words and adverbs are dropped,
    phrases are written as one word ("command line" → cli; "open source" → nothing); a language
    name becomes the filter."""
    terms, language, filler = [], None, set(dictionary["filler"])
    text = small(query)
    for phrase, word in dictionary.get("phrases", {}).items():
        text = re.sub(rf"\b{re.escape(phrase)}\b", word, text)
    for word in re.findall(r"[\w-]+", text):
        if word in dictionary["languages"] and language is None:
            language = dictionary["languages"][word]
        elif {word, singular(word)} & filler or ADVERB.fullmatch(word) or word in terms:
            continue
        else:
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
    query: str, dictionary: Dictionary, max_: int = 8, strong: Sequence[tuple[str, str]] = ()
) -> list[tuple[str, str | None]]:
    """Return up to `max_` (query, sort) variants for GitHub repository search, in order: all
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
    searches += [(" ".join(pair), "stars") for pair in _term_pairs(terms, strong[: max_ // 2])]
    if len(terms) == 2:
        searches += [(f"topic:{term}", "stars") for term in terms]
    qualifier = language_filter.github_qualifier(language)
    return list(dict.fromkeys((text + qualifier, sort) for text, sort in searches))[:max_]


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


def fit_within(words: Sequence[str], max_: int) -> str:
    """Join words with spaces, in order, as long as the text stays within `max_` characters."""
    text = ""
    for word in words:
        if len(f"{text} {word}".strip()) > max_:
            break
        text = f"{text} {word}".strip()
    return text or "".join(words[:1])[:max_]


def term_groups(query: str, dictionary: Dictionary) -> list[set[str]]:
    """Return {term, synonyms} for each search term (used to measure relevance)."""
    terms, _ = parse_terms(query, dictionary)
    return [{term, *dictionary["synonyms"].get(term, [])} for term in terms]


def relevance(candidate: TextRow, term_groups: Groups) -> float:
    """Return the share of term groups found in the candidate's text (name, description, topics,
    README intro)."""
    if not term_groups:
        return 0.0
    text = f"{candidate.get('text') or candidate['name']} {candidate.get('readme_intro', '')}"
    text = re.sub(r"[-_/]", " ", text)
    found = (
        any(matched([term.replace("-", " ")], text) for term in group) for group in term_groups
    )
    return sum(found) / len(term_groups)


def rrf(rank: int, k: int = 10) -> float:
    """Return the reciprocal rank fusion share of one rank. A source's own ranking (GitHub best
    match, npm/crates search score) is summed over several variants."""
    return 1 / (k + rank)


def rrf_order(lists: Iterable[Sequence[str]], weights: Sequence[float] = ()) -> list[str]:
    """Fuse ranked name lists with RRF (`rrf`, k = 10): each name's shares are summed, times the
    list's weight (1 if not given); ties keep first appearance. Used by `fuse` and the need
    texts."""
    score: dict[str, float] = {}
    for i, names in enumerate(lists):
        weight = weights[i] if i < len(weights) else 1.0
        for rank, name in enumerate(names, 1):
            score[name] = score.get(name, 0.0) + weight * rrf(rank)
    return sorted(score, key=lambda name: -score[name])


# The long sentence's own list gets half a vote in fusion. Without the model it is the weakest list
# measured (development set top 10: sentence 16/20, short query 18/20; for a Turkish sentence the
# top 5 were unrelated). With an equal vote it hides what a short query found in one list.
ORIGINAL_WEIGHT = 0.5
# A tool that the model names outright is the strongest single sign. Offline on recorded lists:
# share of fitting tools in the first 5 for queries of real agents 0.42 → 0.50, for everyday needs
# 0.68 → 0.75; for 45 lesser-known tools first place 25 → 29.
NAMES_WEIGHT = 2.0


def fuse(
    original: list[Candidate], extras: list[list[Candidate]], names: list[Candidate]
) -> list[Candidate]:
    """Fuse the model's results into one ranking with RRF (`rrf_order`): the original list, the
    list of each rewritten query and the name guesses found in the catalog. A candidate's row
    comes from the list it first appears in; the model's share shows in `sources` ("model-query",
    "model-name"). Recipes and known values from later lists (into "?" or None cells,
    `candidate_rows.fill`) are added without changing the order. The original sentence list gets
    half a vote (`ORIGINAL_WEIGHT`). Ties keep the original order."""
    by_name: dict[str, Candidate] = {}
    labelled = [
        ("", original),
        *(("model-query", extra) for extra in extras),
        ("model-name", names),
    ]
    for label, ranked in labelled:
        for candidate in ranked:
            kept = by_name.setdefault(candidate["name"].lower(), candidate)
            if label and label not in kept["sources"]:
                kept["sources"].append(label)
            if kept is not candidate:
                _take_later_row(kept, candidate)
    lowered = [[candidate["name"].lower() for candidate in ranked] for _, ranked in labelled]
    order = rrf_order(lowered, [ORIGINAL_WEIGHT, *[1.0] * len(extras), NAMES_WEIGHT])
    return [by_name[name] for name in order]


def _take_later_row(kept: Candidate, later: Candidate) -> None:
    """Add what a later list knows about the same tool: known values for "?" cells and recipes."""
    fill(kept, later)
    if recipes := later.get("recipes"):
        merged = [*kept.get("recipes", []), *recipes]
        kept["recipes"] = list(dict.fromkeys(merged))


# the terms of `score`, in points; `usage_level.USAGE_WEIGHT` is the one for use
RELEVANCE_WEIGHT = 4  # full relevance
SOURCE_WEIGHT = 1.5  # each source after the first
RRF_WEIGHT = 8  # times the summed reciprocal ranks, which are small
MAINTAINED_DAYS = 365  # a push or release this recent gives one point
NOTE_PENALTY = 1.5  # each quality note; an archived repository counts twice


def score(candidate: Candidate, term_groups: Groups, today: date, top: float = 1.0) -> float:
    """Return the ranking score. Relevance weighs most; usage (stars, downloads, dependents,
    awesome lists) is scaled by relevance so a famous but unrelated candidate does not lead. Source
    rank (RRF), number of sources and maintenance in the last year add; each quality note takes off
    a clear amount (archive twice). Relevance is relative to the pool's best (`top`): in a long
    sentence no candidate has every term, and usage should still separate the most relevant."""
    source_names = {label.split(" (")[0] for label in candidate["sources"]} - {"neighbor"}
    share = relevance(candidate, term_groups) / top if top > 0 else 0.0
    last = last_date(candidate)
    return (
        RELEVANCE_WEIGHT * share
        + share * (USAGE_WEIGHT * usage(candidate) + log_scale(candidate.get("awesome")))
        + SOURCE_WEIGHT * (len(source_names) - 1)
        + RRF_WEIGHT * candidate.get("rrf", 0.0)
        + (last is not None and (today - last).days <= MAINTAINED_DAYS)
        - NOTE_PENALTY * (len(quality_notes(candidate, today)) + bool(candidate.get("archived")))
    )


def neighbor_topics(
    candidates: Iterable[Candidate], term_groups: Groups, general: set[str], max_: int = 3
) -> list[str]:
    """Pseudo relevance feedback: the `max_` most common GitHub topics of relevant candidates
    (relevance ≥ 0.5) that are not in the query, not general and on at least two candidates."""
    query_terms = {term for entry in term_groups for term in entry}
    counts = {}
    for candidate in candidates:
        if relevance(candidate, term_groups) < 0.5:
            continue
        for topic in candidate.get("topics") or []:
            if topic not in general and not set(topic.split("-")) <= query_terms:
                counts[topic] = counts.get(topic, 0) + 1
    frequent = sorted(
        (entry for entry, n in counts.items() if n >= 2), key=lambda entry: (-counts[entry], entry)
    )
    return frequent[:max_]


def rank_all(candidates: Iterable[Candidate], term_groups: Groups, today: date) -> list[Candidate]:
    """Sort by score, highest first (relevance relative to the best candidate); ties by stars."""
    candidates = list(candidates)
    top = max((relevance(candidate, term_groups) for candidate in candidates), default=1.0)

    def key(candidate: Candidate) -> tuple[float, int]:
        stars = candidate["stars"] if isinstance(candidate["stars"], int) else -1
        return (-score(candidate, term_groups, today, top), -stars)

    return sorted(candidates, key=key)


DEAD_AGE = 2 * 365  # days without a push or release
DEAD_USAGE = 0.4  # `usage` (0-1) below which an old tool is dead
DEAD_DEMOTION = 10  # live candidates that go before a dead one


def is_dead(candidate: Candidate, today: date) -> bool:
    """Tell whether a candidate is dead: archived, or no push or release for over `DEAD_AGE` and
    weak usage (`usage` < `DEAD_USAGE`: under about 150 stars or a few thousand monthly
    downloads). A finished but widely used tool is not dead, nor is one with no known date."""
    last = last_date(candidate)
    old = last is not None and (today - last).days > DEAD_AGE
    return bool(candidate.get("archived")) or (old and usage(candidate) < DEAD_USAGE)


def demote_dead(candidates: Sequence[Candidate], today: date) -> list[Candidate]:
    """Return the final table order: each dead candidate (`is_dead`) moves behind the next
    `DEAD_DEMOTION` live ones. Nothing is dropped and dead ones keep their order. Relevance and
    source rank can put a small unmaintained repository before a maintained library."""
    live, ordered, pending = 0, [], []  # pending: (live count after which it goes, candidate)
    for candidate in candidates:
        if is_dead(candidate, today):
            pending.append((live + DEAD_DEMOTION, candidate))
            continue
        ordered.append(candidate)
        live += 1
        while pending and pending[0][0] <= live:
            ordered.append(pending.pop(0)[1])
    return ordered + [candidate for _, candidate in pending]


def hn_fits(title: str, link: str | None, term_groups: Groups) -> bool:
    """Tell whether an HN result is a candidate: a GitHub repository link, a query term in title."""
    repo_link = re.fullmatch(r"https?://github\.com/[\w.-]+/[\w.-]+/?", link or "")
    return bool(repo_link) and any(
        matched([term], title) for group in term_groups for term in group
    )
