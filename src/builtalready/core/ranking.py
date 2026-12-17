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
    phrases, language, filler = [], None, set(dictionary["filler"])
    for s in re.findall(r"[\w-]+", small(query)):
        if s in dictionary["languages"] and language is None:
            language = dictionary["languages"][s]
        elif {s, singular(s)} & filler or (s.endswith("ly") and len(s) > 4) or s in phrases:
            continue
        else:
            phrases.append(s)
    return phrases, language


README = " in:name,description,readme"  # README intros are read for what this variant finds
LONG = 4  # with more terms, all terms together (AND) almost never match: pairs only


def singular(phrase: str) -> str:
    """Return a rough singular, because GitHub search does not match plurals (sessions ≠
    session): ies → y; ches, shes, xes and sses lose "es"; otherwise "s" is dropped."""
    if len(phrase) <= 4 or phrase.endswith(("ss", "us", "is")):
        return phrase
    if phrase.endswith("ies"):
        return phrase[:-3] + "y"
    plural_es = phrase.endswith(("ches", "shes", "xes", "sses"))
    return phrase[:-2] if plural_es else phrase.removesuffix("s")


def variants(
    query: str, dictionary: Dictionary, max_: int = 8, strong: Sequence[tuple[str, str]] = ()
) -> list[tuple[str, str | None]]:
    """Return up to `max_` (query, sort) variants for GitHub repository search, in order: all
    terms; synonyms (else singular); all terms in READMEs too, by stars (an established tool whose
    description lacks a term); a joined topic for 2-3 terms (`topic:a-b-c`); every pair
    (neighbors first, original before singular); single topics for 2 terms. Over `LONG` terms the
    first three go (AND matches nothing) and `strong` catalog pairs lead. Topics and pairs sort
    by stars. Every variant gets the language filter; repeats drop."""
    phrases, language = parse_terms(query, dictionary)
    if not phrases:
        return []
    single = [singular(s) for s in phrases]
    es = [dictionary["synonyms"].get(s, [t])[0] for s, t in zip(phrases, single, strict=True)]
    rank = sorted(itertools.combinations(range(len(single)), 2), key=lambda c: c[1] - c[0])
    # Neighbors first: a noun phrase (container image). The original form first (kubernetes and
    # postgres are names), then the singular (GitHub does not match plurals). In a short query
    # both forms of each pair sit together; in a long sentence the originals of all neighbor
    # pairs come first, so the limit is spent on coverage.
    original = [(phrases[i], phrases[j]) for i, j in rank]
    singles = [(single[i], single[j]) for i, j in rank]
    pair = (
        [*strong[: max_ // 2], *original, *singles]  # long sentence: strong catalog pairs first
        if len(phrases) > LONG
        else [b for c in zip(original, singles, strict=True) for b in c]
    )
    candidate = []
    if len(phrases) <= LONG:
        candidate += [
            (" ".join(phrases), None),
            (" ".join(es), None),
            (" ".join(phrases) + README, "stars"),
        ]
    if len(phrases) in (2, 3):
        candidate += [(f"topic:{'-'.join(phrases)}", "stars")]
    candidate += [(" ".join(i), "stars") for i in pair]
    if len(phrases) == 2:
        candidate += [(f"topic:{s}", "stars") for s in phrases]
    extra = f" language:{language}" if language else ""
    return list(dict.fromkeys((q + extra, rank) for q, rank in candidate))[:max_]


def fit_within(phrases: Sequence[str], max_: int) -> str:
    """Join words with spaces, in order, as long as the text stays within `max_` characters."""
    text = ""
    for s in phrases:
        if len(f"{text} {s}".strip()) > max_:
            break
        text = f"{text} {s}".strip()
    return text or phrases[0][:max_]


def term_groups(query: str, dictionary: Dictionary) -> list[set[str]]:
    """Return {term, synonyms} for each search term (used to measure relevance)."""
    phrases, _ = parse_terms(query, dictionary)
    return [{s, *dictionary["synonyms"].get(s, [])} for s in phrases]


def relevance(candidate: Candidate, term_groups: Groups) -> float:
    """Return the share of term groups found in the candidate's text (name, description, topics,
    README intro)."""
    if not term_groups:
        return 0.0
    text = f"{candidate.get('text') or candidate['name']} {candidate.get('readme_intro', '')}"
    text = re.sub(r"[-_/]", " ", text)
    return sum(any(matched([t], text) for t in k) for k in term_groups) / len(term_groups)


def rrf(rank: int, k: int = 10) -> float:
    """Return the reciprocal rank fusion share of one rank. A source's own ranking (GitHub best
    match, npm/crates search score) is summed over several variants."""
    return 1 / (k + rank)


def rrf_order(lists: Iterable[Sequence[str]], weights: Sequence[float] = ()) -> list[str]:
    """Fuse ranked name lists with RRF (`rrf`, k = 10): each name's shares are summed, times the
    list's weight (1 if not given); ties keep first appearance. Used by `fuse` and the need
    texts."""
    score: dict[str, float] = {}
    for i, list_ in enumerate(lists):
        weight = weights[i] if i < len(weights) else 1.0
        for rank, name in enumerate(list_, 1):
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
    row: dict[str, Candidate] = {}
    labelled = [("", original), *(("model-query", e) for e in extras), ("model-name", names)]
    for label, list_ in labelled:
        for a in list_:
            existing = row.setdefault(a["name"].lower(), a)
            if label and label not in existing["sources"]:
                existing["sources"].append(label)
            if existing is not a:
                fill(existing, a)  # a "?" cell takes the known value from a later list
            if existing is not a and a.get("recipes"):
                merged = [*existing.get("recipes", []), *a["recipes"]]
                existing["recipes"] = list(dict.fromkeys(merged))
    lowered = [[a["name"].lower() for a in list_] for _, list_ in labelled]
    rank = rrf_order(lowered, [ORIGINAL_WEIGHT])
    return [row[k] for k in rank]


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
    evidence = [
        ("stars", candidate["stars"]),
        (candidate.get("ecosystem") or "npm", candidate.get("monthly_downloads")),
        ("dependents", candidate.get("dependents")),
        ("brew", candidate.get("brew_installs")),
    ]
    return min(1.0, max(_log(d) / CAP.get(e, CAP["npm"]) for e, d in evidence))


def _last_date(candidate: Candidate) -> date | None:
    dates = [candidate.get(k) for k in ("last_release", "last_push")]
    valid = [t for t in dates if isinstance(t, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", t)]
    return date.fromisoformat(max(valid)) if valid else None


def quality_notes(candidate: Candidate, today: date) -> list[str]:
    """Return notes that push a candidate down without eliminating it: archived, no update for 2
    years, no or unclear license, no sign of use (under 20 stars, no downloads or dependents)."""
    last = _last_date(candidate)
    stars = candidate["stars"] if isinstance(candidate["stars"], int) else 0
    trace = any(
        isinstance(candidate.get(k), int) and candidate[k] > 0
        for k in ("monthly_downloads", "dependents", "awesome", "brew_installs")
    )
    notes = [
        ("archived", bool(candidate.get("archived"))),
        ("no update for 2 years", last is not None and (today - last).days > 2 * 365),
        # GitHub did not detect one; that does not mean there is none
        ("no license detected", candidate["license"] == "none"),
        ("unclear license", candidate["license"] == "NOASSERTION"),
        ("no sign of use", isinstance(candidate["stars"], int) and stars < 20 and not trace),
    ]
    return [n for n, existing in notes if existing]


def score(candidate: Candidate, term_groups: Groups, today: date, top: float = 1.0) -> float:
    """Return the ranking score. Relevance weighs most; usage (stars, downloads, dependents,
    awesome lists) is scaled by relevance so a famous but unrelated candidate does not lead. Source
    rank (RRF), number of sources and maintenance in the last year add; each quality note takes off
    a clear amount (archive twice). Relevance is relative to the pool's best (`top`): in a long
    sentence no candidate has every term, and usage should still separate the most relevant."""
    source = {e.split(" (")[0] for e in candidate["sources"]} - {"neighbor"}
    match = relevance(candidate, term_groups) / top if top > 0 else 0.0
    last = _last_date(candidate)
    return (
        4 * match
        + match * (USAGE * usage(candidate) + _log(candidate.get("awesome")))
        + 1.5 * (len(source) - 1)
        + 8 * candidate.get("rrf", 0.0)
        + (last is not None and (today - last).days <= 365)
        - 1.5 * (len(quality_notes(candidate, today)) + bool(candidate.get("archived")))
    )


def neighbor_topics(
    candidates: Iterable[Candidate], term_groups: Groups, general: set[str], max_: int = 3
) -> list[str]:
    """Pseudo relevance feedback: the `max_` most common GitHub topics of relevant candidates
    (relevance ≥ 0.5) that are not in the query, not general and on at least two candidates."""
    query = {t for k in term_groups for t in k}
    counter = {}
    for a in candidates:
        if relevance(a, term_groups) < 0.5:
            continue
        for topic in a.get("topics") or []:
            if topic not in general and not set(topic.split("-")) <= query:
                counter[topic] = counter.get(topic, 0) + 1
    frequent = sorted((k for k, n in counter.items() if n >= 2), key=lambda k: (-counter[k], k))
    return frequent[:max_]


def rank_all(candidates: Iterable[Candidate], term_groups: Groups, today: date) -> list[Candidate]:
    """Sort by score, highest first (relevance relative to the best candidate); ties by stars."""
    candidates = list(candidates)
    top = max((relevance(a, term_groups) for a in candidates), default=1.0)

    def key(a: Candidate) -> tuple[float, int]:
        stars = a["stars"] if isinstance(a["stars"], int) else -1
        return (-score(a, term_groups, today, top), -stars)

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
    live, rank, pending = 0, [], []  # pending: (live count after which it goes, candidate)
    for a in candidates:
        if is_dead(a, today):
            pending.append((live + DEAD_DEMOTION, a))
            continue
        rank.append(a)
        live += 1
        while pending and pending[0][0] <= live:
            rank.append(pending.pop(0)[1])
    return rank + [a for _, a in pending]


def hn_fits(title: str, link: str | None, term_groups: Groups) -> bool:
    """Tell whether an HN result is a candidate: a GitHub repository link, a query term in title."""
    repo = re.fullmatch(r"https?://github\.com/[\w.-]+/[\w.-]+/?", link or "")
    return bool(repo) and any(matched([t], title) for k in term_groups for t in k)
