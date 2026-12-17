"""Query expansion and ranking (pure).

Terms, GitHub search variants, relevance (does a query term or synonym appear in the candidate's
name, description or topics) and the score. The score is more than stars: relevance, each
source's own ranking (RRF), how many sources found the candidate, usage (downloads, dependents,
awesome lists), recent maintenance, license and archive state. Weights were chosen by measuring
on the gold and development queries; both are now tuned sets, so only unseen queries measure
real accuracy. Weights are few and round to avoid overfitting."""

import itertools
import math
import re
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

from builtalready.core.parsing import Candidate, fill, matched, small

Dictionary = dict[str, Any]  # `data/dictionary.toml`: filler, languages, synonyms, ...
Groups = Sequence[set[str]]  # one {term, synonyms} set per search term (`term_groups`)


def parse_terms(query: str, dictionary: Dictionary) -> tuple[list[str], str | None]:
    """Return the words to search for and a language filter. Filler words and -ly adverbs are
    dropped; a language name becomes the filter."""
    terms, language, filler = [], None, set(dictionary["filler"])
    for word in re.findall(r"[\w-]+", small(query)):
        if word in dictionary["languages"] and language is None:
            language = dictionary["languages"][word]
        elif (
            {word, singular(word)} & filler
            or (word.endswith("ly") and len(word) > 4)
            or word in terms
        ):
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
    (neighbors first, original before singular); single topics for 2 terms. Over `LONG` terms the
    first three go (AND matches nothing) and `strong` catalog pairs lead. Topics and pairs sort
    by stars. Every variant gets the language filter; repeats drop."""
    terms, language = parse_terms(query, dictionary)
    if not terms:
        return []
    singulars = [singular(term) for term in terms]
    synonym_terms = [
        dictionary["synonyms"].get(term, [singular_term])[0]
        for term, singular_term in zip(terms, singulars, strict=True)
    ]
    order = sorted(
        itertools.combinations(range(len(singulars)), 2), key=lambda couple: couple[1] - couple[0]
    )
    # Neighbors first: a noun phrase (container image). The original form first (kubernetes and
    # postgres are names), then the singular (GitHub does not match plurals). In a short query
    # both forms of each pair sit together; in a long sentence the originals of all neighbor
    # pairs come first, so the limit is spent on coverage.
    original = [(terms[i], terms[j]) for i, j in order]
    singles = [(singulars[i], singulars[j]) for i, j in order]
    pairs = (
        [*strong[: max_ // 2], *original, *singles]  # long sentence: strong catalog pairs first
        if len(terms) > LONG
        else [term_pair for couple in zip(original, singles, strict=True) for term_pair in couple]
    )
    searches = []
    if len(terms) <= LONG:
        searches += [
            (" ".join(terms), None),
            (" ".join(synonym_terms), None),
            (" ".join(terms) + README, "stars"),
        ]
    if len(terms) in (2, 3):
        searches += [(f"topic:{'-'.join(terms)}", "stars")]
    searches += [(" ".join(i), "stars") for i in pairs]
    if len(terms) == 2:
        searches += [(f"topic:{term}", "stars") for term in terms]
    language_filter = f" language:{language}" if language else ""
    return list(dict.fromkeys((text + language_filter, order) for text, order in searches))[:max_]


def fit_within(words: Sequence[str], max_: int) -> str:
    """Join words with spaces, in order, as long as the text stays within `max_` characters."""
    text = ""
    for word in words:
        if len(f"{text} {word}".strip()) > max_:
            break
        text = f"{text} {word}".strip()
    return text or words[0][:max_]


def term_groups(query: str, dictionary: Dictionary) -> list[set[str]]:
    """Return {term, synonyms} for each search term (used to measure relevance)."""
    terms, _ = parse_terms(query, dictionary)
    return [{term, *dictionary["synonyms"].get(term, [])} for term in terms]


def relevance(candidate: Candidate, term_groups: Groups) -> float:
    """Return the share of term groups found in the candidate's text (name, description, topics,
    README intro)."""
    if not term_groups:
        return 0.0
    text = f"{candidate.get('text') or candidate['name']} {candidate.get('readme_intro', '')}"
    text = re.sub(r"[-_/]", " ", text)
    return sum(any(matched([term], text) for term in group) for group in term_groups) / len(
        term_groups
    )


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


def fuse(
    original: list[Candidate], extras: list[list[Candidate]], names: list[Candidate]
) -> list[Candidate]:
    """Fuse the model's results into one ranking with RRF (`rrf_order`): the original list, the
    list of each rewritten query and the name guesses found in the catalog. A candidate's row
    comes from the list it first appears in; the model's share shows in `sources` ("model-query",
    "model-name"). Recipes and known values from later lists (into "?" or None cells,
    `parsing.fill`) are added without changing the order. The original sentence list gets half a
    vote (`ORIGINAL_WEIGHT`). Ties keep the original order."""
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
                fill(kept, candidate)  # a "?" cell takes the known value from a later list
            if kept is not candidate and candidate.get("recipes"):
                merged = [*kept.get("recipes", []), *candidate["recipes"]]
                kept["recipes"] = list(dict.fromkeys(merged))
    lowered = [[candidate["name"].lower() for candidate in ranked] for _, ranked in labelled]
    order = rrf_order(lowered, [ORIGINAL_WEIGHT])
    return [by_name[name] for name in order]


def _log(value: object) -> float:
    return math.log10(1 + value) if isinstance(value, int) and value > 0 else 0.0


# Usage on a log scale per ecosystem: log10(value) / log10(cap), at most 1. A cap is the level of a
# source's most used items (monthly downloads: npm ≈ 3·10⁹, PyPI ≈ 10⁹, crates ≈ 3·10⁷; stars ≈
# 3·10⁵; Homebrew 30-day installs ≈ 5·10⁵; dependents ≈ 10⁵). The strongest evidence counts, so
# missing data is no penalty and inflated npm downloads do not push a Go tool down.
USAGE = 8  # with 4, 10k vs 100k stars (0.73 vs 0.91) was under 0.7 points, below the noise
CAP = {"npm": 9.5, "pypi": 9.0, "cargo": 7.5, "stars": 5.5, "brew": 5.7, "dependents": 5.0}


def usage(candidate: Candidate) -> float:
    """Return the strongest usage evidence, 0-1: stars, downloads, dependents, Homebrew installs."""
    signals = [
        ("stars", candidate["stars"]),
        (candidate.get("ecosystem") or "npm", candidate.get("monthly_downloads")),
        ("dependents", candidate.get("dependents")),
        ("brew", candidate.get("brew_installs")),
    ]
    return min(1.0, max(_log(value) / CAP.get(kind, CAP["npm"]) for kind, value in signals))


def _last_date(candidate: Candidate) -> date | None:
    dates = [candidate.get(field) for field in ("last_release", "last_push")]
    valid = [
        text for text in dates if isinstance(text, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", text)
    ]
    return date.fromisoformat(max(valid)) if valid else None


def quality_notes(candidate: Candidate, today: date) -> list[str]:
    """Return notes that push a candidate down without eliminating it: archived, no update for 2
    years, no or unclear license, no sign of use (under 20 stars, no downloads or dependents)."""
    last = _last_date(candidate)
    stars = candidate["stars"] if isinstance(candidate["stars"], int) else 0
    sign_of_use = any(
        isinstance(candidate.get(field), int) and candidate[field] > 0
        for field in ("monthly_downloads", "dependents", "awesome", "brew_installs")
    )
    checks = [
        ("archived", bool(candidate.get("archived"))),
        ("no update for 2 years", last is not None and (today - last).days > 2 * 365),
        # GitHub did not detect one; that does not mean there is none
        ("no license detected", candidate["license"] == "none"),
        ("unclear license", candidate["license"] == "NOASSERTION"),
        ("no sign of use", isinstance(candidate["stars"], int) and stars < 20 and not sign_of_use),
    ]
    return [note for note, applies in checks if applies]


def score(candidate: Candidate, term_groups: Groups, today: date, top: float = 1.0) -> float:
    """Return the ranking score. Relevance weighs most; usage (stars, downloads, dependents,
    awesome lists) is scaled by relevance so a famous but unrelated candidate does not lead. Source
    rank (RRF), number of sources and maintenance in the last year add; each quality note takes off
    a clear amount (archive twice). Relevance is relative to the pool's best (`top`): in a long
    sentence no candidate has every term, and usage should still separate the most relevant."""
    source_names = {label.split(" (")[0] for label in candidate["sources"]} - {"neighbor"}
    share = relevance(candidate, term_groups) / top if top > 0 else 0.0
    last = _last_date(candidate)
    return (
        4 * share
        + share * (USAGE * usage(candidate) + _log(candidate.get("awesome")))
        + 1.5 * (len(source_names) - 1)
        + 8 * candidate.get("rrf", 0.0)
        + (last is not None and (today - last).days <= 365)
        - 1.5 * (len(quality_notes(candidate, today)) + bool(candidate.get("archived")))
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


DEAD_AGE, DEAD_USAGE, DEAD_DEMOTION = 2 * 365, 0.4, 10  # days; usage 0-1; live ones to pass


def is_dead(candidate: Candidate, today: date) -> bool:
    """Tell whether a candidate is dead: archived, or no push or release for over `DEAD_AGE` and
    weak usage (`usage` < `DEAD_USAGE`: under about 150 stars or a few thousand monthly
    downloads). A finished but widely used tool is not dead, nor is one with no known date."""
    last = _last_date(candidate)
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
