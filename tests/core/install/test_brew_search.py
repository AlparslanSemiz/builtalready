"""Local search in a package manager index (pure, no network)."""

import re

import pytest

from builtalready.core import candidate_rows
from builtalready.core.install import brew_search
from builtalready.core.install.brew_search import BrewRecord
from builtalready.core.need import search_terms
from builtalready.core.selection import ranking

DICTIONARY = {"filler": ["a", "for"], "languages": {}, "synonyms": {}}
FORMULAS = [
    {
        "name": "tmux",
        "desc": "Terminal multiplexer",
        "homepage": "https://tmux.github.io/",
        "urls": {"head": {"url": "https://github.com/tmux/tmux.git"}},
    },
    {"name": "kapp", "desc": "Deploy application packages", "homepage": "https://x.dev"},
    {
        "name": "scan",
        "desc": "Vulnerability scanner for container images",
        "urls": {"stable": {"url": "https://github.com/o/scan/archive/v1.tar.gz"}},
    },
] + [{"name": f"app{i}", "desc": "an application", "homepage": ""} for i in range(20)]
INSTALLS = {"formula": {"items": [{"formula": "tmux", "count": "120,345"}]}, "cask": {}}


def _parse(address):
    """A test resolver (the real one, `github_urls.github_repo`, is tested with the I/O layer)."""
    m = re.search(r"github\.com/([\w-]+/[\w-]+)", address) if isinstance(address, str) else None
    return m.group(1) if m else None


def records():
    return brew_search.brew_records(
        FORMULAS, [{"token": "t", "desc": "Terminal app"}], INSTALLS, _parse
    )


def test_brew_record_resolves_its_repository_and_reads_the_install_count():
    tmux, kapp, scan = records()[:3]
    assert (tmux.repo, tmux.installs) == ("tmux/tmux", 120345)
    assert kapp.repo is None and scan.repo == "o/scan"


def test_selective_term_outweighs_a_general_term():
    """In a long sentence a rare term (container) weighs more than a common one (application):
    records with only the general term do not pass the threshold."""
    groups = search_terms.term_groups("application vulnerabilities container image", DICTIONARY)
    found = [k.name for _, k in brew_search.search_local(records(), groups)]
    assert found == ["scan"]


def test_brew_candidate_merges_with_the_github_candidate_and_brings_its_description():
    """An established tool with a weak description ("source code") gains relevance from the
    Homebrew description."""
    groups = search_terms.term_groups("terminal multiplexer", DICTIONARY)
    (_, record), *_ = brew_search.search_local(records(), groups)
    github = {"full_name": "tmux/tmux", "description": "tmux source code", "topics": []}
    candidates = {}
    candidate_rows.add_candidates(
        candidates, [candidate_rows.candidate_from_repo(github)], "github-search"
    )
    assert ranking.relevance(candidates["tmux/tmux"], groups) == 0
    candidate_rows.add_candidates(candidates, [brew_search.brew_candidate(record, 1)], "homebrew")
    tmux = candidates["tmux/tmux"]
    assert tmux["sources"] == ["github-search", "homebrew"] and tmux["packaged_in"] == [
        "brew formula"
    ]
    assert ranking.relevance(tmux, groups) == 1 and tmux["brew_installs"] == 120345
    assert brew_search.package_note(tmux) == ["brew formula: 120,345 installs/30 days"]


def _search(records, query):
    return [
        k.name
        for _, k in brew_search.search_local(records, search_terms.term_groups(query, DICTIONARY))
    ]


def _k(name, description, installs=0):
    return BrewRecord(name, description, None, installs, "formula", None)


def test_short_query_half_relevance_passes_and_ties_go_to_more_installs():
    """Two equally weighted terms: a record with one of them (relevance 0.5) is at the threshold;
    on equal relevance more installs come first."""
    filler = [_k(f"f{i}", "filler") for i in range(10)]
    records = [_k("both", "alpha beta", 1), _k("few", "alpha", 10), _k("many", "beta", 500)]
    assert _search(records + filler, "alpha beta") == ["both", "many", "few"]


def test_long_sentence_needs_two_terms_and_has_a_lower_threshold():
    """With more than three terms: a record with one selective term is dropped (two terms needed);
    a record with two common terms but low relevance is dropped too (threshold)."""
    filler = [_k(f"f{i}", "apple banana") for i in range(10)]
    records = [_k("single", "quantum"), _k("good", "quantum zebra"), _k("common", "apple banana")]
    assert _search(records + filler, "quantum zebra apple banana") == ["good"]


def test_a_formula_row_before_its_repository_row_leaves_and_the_repository_keeps_its_place():
    formula = brew_search.brew_candidate(BrewRecord("a", "", None, 9, "formula", "npm:a"), 1) | {
        "sources": []
    }
    npm = {"manager": "npm", "name": "a", "confirmed_by": "manifest"}
    other, repo = (
        {"name": "x/b", "url": "", "sources": []},
        {"name": "o/a", "url": "", "sources": [], "packages": [npm]},
    )
    found = brew_search.one_row([formula, other, repo], {"npm:a": ["a", "a@1"]})
    assert found == [other, repo] and repo["packages"][0]["name"] == "a"


@pytest.mark.parametrize(
    ("url", "package"),
    [
        ("https://registry.npmjs.org/likec4/-/likec4-1.0.0.tgz", "npm:likec4"),
        ("https://registry.npmjs.org/@Scope/Tool/-/Tool-1.0.0.tgz", "npm:@scope/tool"),
        ("https://registry.npmjs.org/likec4", None),
        ("https://files.pythonhosted.org/packages/ab/cd/My_Tool-1.2.tar.gz", "pypi:my-tool"),
        ("https://pypi.org/packages/source/x/xkcd/xkcd-2.0.zip", "pypi:xkcd"),
        ("https://pypi.org/simple/xkcd/xkcd-2.0.zip", None),
        ("https://static.crates.io/crates/RipGrep/ripgrep-14.0.0.crate", "cargo:ripgrep"),
        ("http://static.crates.io/crates/ripgrep/ripgrep-14.0.0.crate", None),
        ("https://x.dev/tool-1.0.tar.gz", None),
        (None, None),
    ],
)
def test_the_release_file_of_a_formula_names_its_registry_package(url, package):
    assert brew_search.source_package(url) == package


@pytest.mark.parametrize(("terms", "hits"), [(["pdf", "a", "b"], 1), (["pdf", "a", "b", "c"], 0)])
def test_a_long_query_needs_two_matching_terms(terms, hits):
    records = [BrewRecord("pdfx", "pdf", None, 1, "formula", None)]
    records += [BrewRecord(f"n{i}", "a b c", None, 1, "formula", None) for i in range(30)]
    found = brew_search.search_local(records, [{term} for term in terms], limit=50)
    assert sum(record.name == "pdfx" for _, record in found) == hits


def test_the_homepage_of_an_app_goes_before_its_download_address():
    """The files of an app may lie in another repository (a mirror, a release helper)."""
    cask = {
        "token": "app",
        "homepage": "https://github.com/o/app",
        "url": "https://github.com/o/app-releases/releases/download/1/app.dmg",
    }
    assert brew_search._cask_record(cask, {}, _parse).repo == "o/app"
