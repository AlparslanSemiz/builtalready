"""Query expansion, merging and ranking (pure, no network)."""

import math
import re
from datetime import date
from typing import Any

import pytest

from builtalready.core import candidate_rows, quality, word_match
from builtalready.core.need import language_filter
from builtalready.core.selection import ranking
from builtalready.core.texts import package_records, readme_text
from builtalready.infra.files import read_toml

DICTIONARY = {
    "filler": ["to", "a", "tool"],
    "languages": {"python": "python"},
    "synonyms": {"scanner": ["scanning"], "pr": ["pull request"]},
}
TODAY = date(2026, 12, 14)


def test_variants_have_language_filter_synonyms_topics_and_a_limit():
    assert ranking.variants("secret scanner", DICTIONARY) == [
        ("secret scanner", None),
        ("secret scanning", None),
        ("secret scanner in:name,description,readme", "stars"),  # README too, for two terms
        ("topic:secret-scanner", "stars"),
        ("secret scanner", "stars"),
        ("topic:secret", "stars"),
        ("topic:scanner", "stars"),
    ]
    endpoint = ranking.variants("issue to pr agent python", DICTIONARY)
    assert endpoint[:2] == [
        ("issue pr agent language:python", None),
        ("issue pull request agent language:python", None),
    ]
    assert ("issue agent language:python", "stars") in endpoint  # every pair for three terms
    assert len(ranking.variants("a b c d e f g h", DICTIONARY, max_=4)) == 4
    long = ranking.variants("record terminal sessions share", DICTIONARY)
    assert ("record terminal sessions share", None) in long  # all terms as they are
    assert ("record terminal session share", None) in long  # singular when there is no synonym
    assert ("terminal session", "stars") in long  # the singular form in pairs too
    assert ranking.variants("a tool to", DICTIONARY) == []


def repo(name, stars, description, **extra):
    r = {"full_name": name, "stargazers_count": stars, "description": description, "topics": []}
    return candidate_rows.candidate_from_repo(r | extra)


def _parse(address):
    """A test resolver (the real one, `github_urls.github_repo`, is tested with the I/O layer)."""
    m = re.search(r"github\.com/([\w-]+/[\w-]+)", address) if isinstance(address, str) else None
    return m.group(1) if m else None


def test_package_resolves_to_its_repository_and_merges_with_the_github_candidate():
    npm = {
        "package": {"name": "x-cli", "links": {"repository": "git+https://github.com/o/x.git"}},
        "downloads": {"monthly": 900},
    }
    candidates = {}
    candidate_rows.add_candidates(
        candidates, [repo("o/X", 5, "x") | {"rrf": ranking.rrf(1)}], "github-search"
    )
    candidate_rows.add_candidates(
        candidates, [package_records.npm_candidate(npm, _parse) | {"rrf": ranking.rrf(2)}], "npm"
    )
    candidate_rows.add_candidates(
        candidates,
        [package_records.crate_candidate({"name": "solo", "recent_downloads": 30}, _parse)],
        "crates.io",
    )
    assert candidates["o/x"]["sources"] == ["github-search", "npm"]
    assert candidates["o/x"]["monthly_downloads"] == 900 and candidates["o/x"]["stars"] == 5
    assert candidates["o/x"]["rrf"] == 1 / 11 + 1 / 12  # both sources' ranks add up
    assert candidates["solo"]["url"] == "https://crates.io/crates/solo"


def test_ranking_uses_relevance_and_maintenance_not_only_stars():
    groups = ranking.term_groups("secret scanner", DICTIONARY)
    famous = repo("h/vault", 30000, "manage secrets", pushed_at="2026-12-01")
    correct = repo("g/leaks", 3000, "secret scanning for git", pushed_at="2026-12-01")
    archive = repo("e/old", 3000, "secret scanner", pushed_at="2019-01-01", archived=True)
    for a in (famous, correct, archive):
        a["sources"] = ["github-search"]
        a["license"] = "MIT"
    rank = ranking.rank_all([famous, archive, correct], groups, TODAY)
    assert [a["name"] for a in rank] == ["g/leaks", "h/vault", "e/old"]


def test_hn_needs_a_repository_link_and_a_term_in_the_title():
    groups = ranking.term_groups("secret scanner", DICTIONARY)
    assert ranking.hn_fits("Show HN: a secret scanner", "https://github.com/a/b", groups)
    assert not ranking.hn_fits("Show HN: a secret scanner", "https://a.dev/blog", groups)
    assert not ranking.hn_fits("Show HN: my editor", "https://github.com/a/b", groups)


def test_quality_notes_are_a_clear_penalty_not_elimination():
    groups = ranking.term_groups("secret scanner", DICTIONARY)
    good = repo("o/a", 500, "secret scanner", pushed_at="2026-11-01")
    weak = repo("o/b", 5, "secret scanner", pushed_at="2023-01-01")
    good["license"], weak["license"] = "MIT", "NOASSERTION"
    for a in (good, weak):
        a["sources"] = ["github-search"]
    assert quality.quality_notes(good, TODAY) == []
    assert quality.quality_notes(weak, TODAY) == [
        "no update for 2 years",
        "unclear license",
        "no sign of use",
    ]
    assert ranking.score(good, groups, TODAY) - ranking.score(weak, groups, TODAY) > 4.5
    assert [a["name"] for a in ranking.rank_all([weak], groups, TODAY)] == ["o/b"]  # not eliminated


def test_relevance_is_relative_to_the_pool_so_a_common_tool_beats_an_extra_source():
    """In a long sentence nobody has every term (relevance 0.5): between two equally relevant
    candidates, an established tool with 100k stars beats one with 5k stars seen in one more
    source."""
    groups = ranking.term_groups("bundle frontend modules", DICTIONARY)
    famous = repo("o/famous", 100_000, "frontend tooling", pushed_at="2026-11-01")
    few = repo("o/few", 5_000, "frontend kit", pushed_at="2026-11-01")
    famous["sources"], few["sources"] = ["github-search"], ["github-search", "npm"]
    for a in (famous, few):
        a["license"] = "MIT"
    assert ranking.relevance(famous, groups) == ranking.relevance(few, groups) < 1
    assert [a["name"] for a in ranking.rank_all([few, famous], groups, TODAY)] == [
        "o/famous",
        "o/few",
    ]


def test_long_sentence_puts_strong_pairs_first_short_query_ignores_them():
    long = "web server that sits in front of apps and gets tls certificates"
    strong = [("tls", "certificates"), ("web", "front"), ("a", "b"), ("c", "d"), ("e", "f")]
    queries = [q for q, _ in ranking.variants(long, DICTIONARY, strong=strong)]
    assert queries[:4] == ["tls certificates", "web front", "a b", "c d"]  # at most half
    assert "e f" not in queries and "web server" in queries  # neighbor pairs stay too
    short = [q for q, _ in ranking.variants("secret scanner", DICTIONARY, strong=strong)]
    assert "tls certificates" not in short


def test_neighbor_topics_come_from_relevant_candidates_and_skip_query_and_general():
    groups = ranking.term_groups("secret scanner", DICTIONARY)
    candidates = [
        repo("o/a", 1, "secret scanner", topics=["secret-scanner", "leak-detection", "python"]),
        repo("o/b", 1, "secret scanning", topics=["leak-detection", "python", "dlp"]),
        repo("o/c", 1, "a game", topics=["dlp", "dlp"]),  # an unrelated candidate does not count
    ]
    assert ranking.neighbor_topics(candidates, groups, {"python"}) == ["leak-detection"]


def test_relevance_tolerates_plurals_and_suffixes():
    groups = ranking.term_groups("dependency vulnerability scanner", DICTIONARY)
    audit = repo("p/audit", 10, "audits dependency trees for known vulnerabilities")
    assert ranking.relevance(audit, groups) == 2 / 3  # vulnerability ~ vulnerabilities
    readme = (
        '<p><img src="l.png"></p>\n# T\n[![b](https://x/b.svg)](https://x) T is a [fast](#a) tool.'
    )
    assert readme_text.readme_intro(readme) == "T T is a fast tool."


def test_long_sentence_drops_filler_and_puts_neighbor_pairs_first():
    """A natural sentence: filler drops (also in singular form: checks → check); with more than
    four terms all terms are not searched together (AND matches nothing) and neighbor pairs come
    first."""
    dictionary = DICTIONARY | {
        "filler": ["is", "there", "an", "existing", "tool", "that", "check", "in", "a", "my"]
    }
    sentence = "Is there an existing tool that checks known vulnerabilities in a container image?"
    assert ranking.parse_terms(sentence, dictionary)[0] == [
        "known",
        "vulnerabilities",
        "container",
        "image",
    ]
    long = ranking.variants(sentence.replace("image", "image layers my searches"), dictionary)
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
        assert (pair, "stars") in ranking.variants(query, DICTIONARY), query
    assert ranking.singular("searches") == "search" and ranking.singular("process") == "process"


def test_usage_scales_within_its_ecosystem_and_missing_data_is_no_penalty():
    """A tool with only stars or Homebrew installs does not fall behind inflated npm downloads;
    a missing measure is no penalty (the strongest evidence counts)."""
    npm = {
        "stars": 300,
        "monthly_downloads": 5_000_000,
        "ecosystem": "npm",
    }  # was ahead with the old sum
    go = {"stars": 20_000, "brew_installs": 20_000}
    assert ranking.usage(go) > ranking.usage(npm)
    assert ranking.usage({"stars": 20_000}) == ranking.usage(go | {"dependents": "?"})
    assert ranking.usage({"stars": 10**7}) == 1.0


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


def test_fuse_uses_rrf_k10_keeps_original_order_on_ties_and_marks_model_sources():
    a, b, c = ({"name": x, "sources": ["hn"]} for x in ("o/A", "o/b", "o/c"))
    extra = [{"name": "O/C", "sources": ["npm"]}, {"name": "o/d", "sources": ["npm"]}]
    rank = ranking.fuse([a, b, c], [extra], [{"name": "o/d", "sources": []}])
    # original has half a vote: d 1/12 + 1/11, c 0.5/13 + 1/11, A 0.5/11, b 0.5/12 (lower-cased)
    assert [x["name"] for x in rank] == ["o/d", "o/c", "o/A", "o/b"]
    assert c["sources"] == ["hn", "model-query"] and a["sources"] == ["hn"]
    assert rank[0] is extra[1] and extra[1]["sources"] == ["npm", "model-query", "model-name"]
    assert ranking.fuse([b, a], [], []) == [b, a]  # no model share: same order
    filler = [{"name": f"d/{i}", "sources": []} for i in range(11)]
    y = {"name": "o/y", "sources": []}
    rank = ranking.fuse([], [[a, *filler, y], [*filler[::-1], y]], [])
    # k = 10: a single 1st (1/11) beats a 13th and a 12th (1/23 + 1/22); with k = 60 it would not
    assert rank.index(a) < rank.index(y)
    rank = ranking.fuse([a, *filler, y], [[*filler[::-1], y]], [])
    assert rank.index(y) < rank.index(
        a
    )  # the original's 1st has half a vote: 0.5/11 < 0.5/23 + 1/22


def test_rrf_order_of_name_lists_and_fuse_merges_recipes_without_changing_order():
    assert ranking.rrf_order([["a", "b", "c"], ["c", "d"], ["c"]]) == ["c", "a", "b", "d"]
    assert ranking.rrf_order([["x", "y"], ["y", "x"]]) == ["x", "y"]  # ties: first seen
    assert ranking.rrf_order([["x", "y"], ["y", "x"]], [0.5]) == ["y", "x"]  # half a vote
    original = [
        {"name": "o/a", "sources": []},
        {"name": "o/b", "sources": [], "recipes": ["debian"]},
    ]
    lower = [
        {"name": "O/B", "sources": [], "recipes": ["awesome", "debian"]},
        {"name": "o/a", "sources": []},
    ]
    rank = ranking.fuse(original, [lower], [])
    # half vote: b 0.5/12 + 1/11 > a 0.5/11 + 1/12; the row comes from the first (original) list
    assert [x["name"] for x in rank] == ["o/b", "o/a"] and rank[0] is original[1]
    assert rank[0]["recipes"] == ["debian", "awesome"] and "recipes" not in rank[1]


def test_fuse_fills_question_mark_cells_from_later_lists_without_changing_order():
    """The candidate comes first from the original list (from brew, no metrics) and the name
    guess comes filled from the catalog; the table shows the known value, not '?'. The order comes
    from RRF only."""
    brew = candidate_rows.empty_candidate("o/a", "https://github.com/o/a") | {
        "stars": "?",
        "license": "?",
    }
    catalog = candidate_rows.empty_candidate("o/a", "https://github.com/o/a") | {
        "stars": 900,
        "license": "MIT",
    }
    catalog |= {"description": "JSON Schema CLI", "last_push": None}
    other = [
        candidate_rows.empty_candidate(f"o/b{i}", f"https://github.com/o/b{i}") for i in range(2)
    ]
    original = [other[0], brew, other[1]]
    result = ranking.fuse(original, [[other[1]]], [catalog])
    rank = ranking.rrf_order(
        [["o/b0", "o/a", "o/b1"], ["o/b1"], ["o/a"]], [ranking.ORIGINAL_WEIGHT]
    )
    assert [a["name"] for a in result] == rank
    filled = next(a for a in result if a["name"] == "o/a")
    assert filled is brew and (filled["stars"], filled["license"]) == (900, "MIT")
    assert filled["description"] == "JSON Schema CLI" and filled["last_push"] == "?"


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
    assert ranking.parse_terms(query, dictionary)[0] == terms


def test_a_hyphen_in_the_query_matches_text_with_and_without_it():
    groups = ranking.term_groups("self-hosted wiki", read_toml("dictionary.toml"))
    for text in ("a self-hosted wiki", "Self hosted wiki", "wiki selfhosted"):
        assert ranking.relevance({"name": "o/a", "text": text}, groups) == 1


def test_turkish_capital_dotted_i_does_not_break_search_terms():
    """'\u0130zmir' does not become 'zmir' (the U+0307 that lower() adds is dropped); I does not
    become dotless (API, CLI stay)."""
    dictionary = {"filler": [], "languages": {}, "synonyms": {}}
    assert ranking.parse_terms("İzmir hava DURUMU CLI API", dictionary)[0] == [
        "izmir",
        "hava",
        "durumu",
        "cli",
        "api",
    ]
    assert word_match.words("İSTANBUL trafik") == ["istanbul", "trafik"]
    assert word_match.matched(["izmir"], "İzmir weather station") == 1


def _bare(**extra):
    """A candidate with every score part at zero: relevance 1, no usage, no notes, one source."""
    return (
        candidate_rows.empty_candidate("o/a", "")
        | {"text": "secret scanner", "sources": ["github-search"]}
        | extra
    )


def test_each_score_part_relevance_rrf_maintenance_archive_neighbor():
    """One case per score part: the score gap between two candidates that differ only in it."""
    k = ranking.term_groups("secret scanner", DICTIONARY)

    def score(**extra):
        return ranking.score(_bare(**extra), k, TODAY)

    assert score() == 4.0 and score(text="other") == 0.0  # relevance, weight 4
    assert score(rrf=0.1) - score() == pytest.approx(0.8)  # source rank, weight 8
    # maintained in the last year
    assert score(last_push="2026-06-01") - score(last_push="2025-08-01") == 1.0
    assert score() - score(archived=True) == 3.0  # archive: the note penalty, twice
    assert score(sources=["github-search", "neighbor (topic:x)"]) == score()  # neighbor not counted
    assert score(sources=["github-search", "npm"]) - score() == 1.5


def test_equal_score_puts_more_stars_first():
    k = ranking.term_groups("secret scanner", DICTIONARY)
    few, many = (
        _bare(name=name, stars=y, monthly_downloads=10**12)
        for name, y in (("o/few", 10), ("o/many", 900))
    )
    assert ranking.score(few, k, TODAY) == ranking.score(many, k, TODAY)
    assert [a["name"] for a in ranking.rank_all([few, many], k, TODAY)] == ["o/many", "o/few"]


def test_usage_cap_depends_on_ecosystem_and_relevance_treats_separators_as_spaces():
    npm, cargo = (
        {"stars": "?", "monthly_downloads": 10**6, "ecosystem": e} for e in ("npm", "cargo")
    )
    assert ranking.usage(cargo) == pytest.approx(math.log10(1 + 10**6) / 7.5)
    assert ranking.usage(npm) == pytest.approx(math.log10(1 + 10**6) / 9.5)
    groups = ranking.term_groups("secret scanner", DICTIONARY)
    assert ranking.relevance({"name": "o/secret_scanner"}, groups) == 1.0  # _ - / count as spaces


def test_singular_leaves_words_of_four_letters_or_less():
    words = ("apis", "logs", "bus", "tools")
    assert [ranking.singular(s) for s in words] == ["apis", "logs", "bus", "tool"]


@pytest.mark.parametrize(
    "link",
    [
        "https://github.com/a",
        "https://github.com/a/b/issues/1",
        "https://github.com/a/b/blob/x.md",
        "https://gist.github.com/a/b",
    ],
)
def test_github_link_that_is_not_a_repository_is_no_hn_candidate(link):
    groups = ranking.term_groups("secret scanner", DICTIONARY)
    assert not ranking.hn_fits("Show HN: a secret scanner", link, groups)
    assert ranking.hn_fits("Show HN: a secret scanner", "https://github.com/a/b/", groups)


def _a(
    name: str, push: str = "2026-12-01", stars: int = 30, **extra: Any
) -> Any:  # a partial candidate row
    return {"name": name, "stars": stars, "last_push": push, "last_release": "?", **extra}


def test_dead_means_old_and_unused_or_archived_not_finished_and_used():
    assert ranking.is_dead(_a("o/old", "2021-04-22"), TODAY)
    assert ranking.is_dead(_a("o/archived", archived=True), TODAY)
    assert not ranking.is_dead(_a("o/new"), TODAY)
    assert not ranking.is_dead(_a("o/stable", "2021-01-01", 5000), TODAY)  # finished, widely used
    assert not ranking.is_dead(
        _a("o/downloads", "2021-01-01", ecosystem="pypi", monthly_downloads=50_000), TODAY
    )
    assert not ranking.is_dead(_a("o/release", "2021-01-01", last_release="2026-01-01"), TODAY)
    assert not ranking.is_dead(_a("o/undated", "?"), TODAY)


def test_dead_candidate_moves_behind_ten_live_ones_without_elimination():
    dead = [_a("o/dead1", "2019-01-01"), _a("o/dead2", "2019-01-01")]
    live = [_a(f"o/c{i}") for i in range(12)]
    rank = [a["name"] for a in ranking.demote_dead([*dead, *live], TODAY)]
    assert rank[:10] == [f"o/c{i}" for i in range(10)]
    assert rank[10:12] == ["o/dead1", "o/dead2"] and len(rank) == 14
    short = [a["name"] for a in ranking.demote_dead([dead[0], *live[:3]], TODAY)]
    assert short == [
        "o/c0",
        "o/c1",
        "o/c2",
        "o/dead1",
    ]  # to the end if there are not enough live ones


def test_javascript_filter_keeps_typescript_but_not_the_other_way_round():
    """A JavaScript library is often written in TypeScript; a TypeScript one is not JavaScript."""
    dictionary = read_toml("dictionary.toml")
    language = ranking.parse_terms("scroll snap javascript", dictionary)[1]
    assert language == "javascript"
    assert language_filter.kept(language) == ["javascript", "typescript"]
    assert language_filter.kept("typescript") == ["typescript"]
    both = " language:javascript language:typescript"
    assert all(q.endswith(both) for q, _ in ranking.variants("scroll snap javascript", dictionary))
    for query, _ in ranking.variants("scroll snap typescript", dictionary):
        assert query.endswith(" language:typescript") and "javascript" not in query
