"""Query expansion, merging and ranking (pure, no network)."""

import math
import re
from datetime import date
from typing import Any

import pytest

from builtalready.core import candidate_rows, quality
from builtalready.core.need import language_filter, search_terms
from builtalready.core.selection import ranking
from builtalready.core.texts import package_records
from builtalready.infra.files import read_toml
from tests import factories

DICTIONARY = {
    "filler": ["to", "a", "tool"],
    "languages": {"python": "python"},
    "synonyms": {"scanner": ["scanning"], "pr": ["pull request"]},
}
TODAY = date(2026, 12, 14)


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
    groups = search_terms.term_groups("secret scanner", DICTIONARY)
    famous = repo("h/vault", 30000, "manage secrets", pushed_at="2026-12-01")
    correct = repo("g/leaks", 3000, "secret scanning for git", pushed_at="2026-12-01")
    archive = repo("e/old", 3000, "secret scanner", pushed_at="2019-01-01", archived=True)
    for a in (famous, correct, archive):
        a["sources"] = ["github-search"]
        a["license"] = "MIT"
    rank = ranking.rank_all([famous, archive, correct], groups, TODAY)
    assert [a["name"] for a in rank] == ["g/leaks", "h/vault", "e/old"]


def test_hn_needs_a_repository_link_and_a_term_in_the_title():
    groups = search_terms.term_groups("secret scanner", DICTIONARY)
    assert ranking.hn_fits("Show HN: a secret scanner", "https://github.com/a/b", groups)
    assert not ranking.hn_fits("Show HN: a secret scanner", "https://a.dev/blog", groups)
    assert not ranking.hn_fits("Show HN: my editor", "https://github.com/a/b", groups)


def test_quality_notes_are_a_clear_penalty_not_elimination():
    groups = search_terms.term_groups("secret scanner", DICTIONARY)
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
    groups = search_terms.term_groups("bundle frontend modules", DICTIONARY)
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
    queries = [q for q, _ in search_terms.variants(long, DICTIONARY, strong=strong)]
    assert queries[:4] == ["tls certificates", "web front", "a b", "c d"]  # at most half
    assert "e f" not in queries and "web server" in queries  # neighbor pairs stay too
    short = [q for q, _ in search_terms.variants("secret scanner", DICTIONARY, strong=strong)]
    assert "tls certificates" not in short


def test_neighbor_topics_come_from_relevant_candidates_and_skip_query_and_general():
    groups = search_terms.term_groups("secret scanner", DICTIONARY)
    candidates = [
        repo("o/a", 1, "secret scanner", topics=["secret-scanner", "leak-detection", "python"]),
        repo("o/b", 1, "secret scanning", topics=["secret-scanner", "leak-detection", "dlp"]),
        repo("o/c", 1, "a game", topics=["dlp", "dlp"]),  # an unrelated candidate does not count
    ]
    assert ranking.neighbor_topics(candidates, groups, {"python"}) == ["leak-detection"]


def test_relevance_tolerates_plurals_and_suffixes():
    groups = search_terms.term_groups("dependency vulnerability scanner", DICTIONARY)
    audit = repo("p/audit", 10, "audits dependency trees for known vulnerabilities")
    assert ranking.relevance(audit, groups) == 2 / 3  # vulnerability ~ vulnerabilities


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


def _bare(**extra):
    """A candidate with every score part at zero: relevance 1, no usage, no notes, one source."""
    return (
        candidate_rows.empty_candidate("o/a", "")
        | {"text": "secret scanner", "sources": ["github-search"]}
        | extra
    )


def test_each_score_part_relevance_rrf_maintenance_archive_neighbor():
    """One case per score part: the score gap between two candidates that differ only in it."""
    k = search_terms.term_groups("secret scanner", DICTIONARY)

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
    k = search_terms.term_groups("secret scanner", DICTIONARY)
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
    groups = search_terms.term_groups("secret scanner", DICTIONARY)
    assert ranking.relevance({"name": "o/secret_scanner"}, groups) == 1.0  # _ - / count as spaces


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
    groups = search_terms.term_groups("secret scanner", DICTIONARY)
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
    language = search_terms.parse_terms("scroll snap javascript", dictionary)[1]
    assert language == "javascript"
    assert language_filter.kept(language) == ["javascript", "typescript"]
    assert language_filter.kept("typescript") == ["typescript"]
    both = " language:javascript language:typescript"
    assert all(
        q.endswith(both) for q, _ in search_terms.variants("scroll snap javascript", dictionary)
    )
    for query, _ in search_terms.variants("scroll snap typescript", dictionary):
        assert query.endswith(" language:typescript") and "javascript" not in query


@pytest.mark.parametrize(("pushed", "dead"), [("2024-12-14", False), ("2024-06-14", True)])
def test_an_unused_tool_without_a_push_for_two_years_is_dead(pushed, dead):
    old = factories.candidate(stars=3, last_push=pushed)
    assert ranking.is_dead(old, TODAY) is dead


def test_a_push_exactly_a_year_ago_still_counts_as_maintained():
    year, older = (
        ranking.score(factories.candidate(last_push=day), [{"x"}], TODAY)
        for day in ("2025-12-14", "2025-12-13")
    )
    assert year - older == 1


def test_a_dead_tool_that_does_the_job_stays_before_those_that_do_not():
    dead = _a("o/freedots", "2014-01-01") | {"match": "yes"}
    part = _a("o/part") | {"match": "part"}
    wrong = [_a(f"o/no{n}") | {"match": "no"} for n in range(4)]
    names = [row["name"] for row in ranking.demote_dead([dead, part, *wrong], TODAY)]
    assert names[:3] == ["o/part", "o/freedots", "o/no0"]
