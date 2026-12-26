"""Queries of one search that each miss a wording at GitHub: the reader sees every reason."""

from builtalready.core.result import merge_notes
from builtalready.core.view import json_view, render
from builtalready.search import one_query
from builtalready.sources import remote_search
from tests import factories

GITHUB = {"name": "github-search", "scanner": "github-search"}


def _query_result(query):
    unavailable = {}
    one_query.search_source(GITHUB, query, unavailable)
    return factories.result(factories.candidate("o/a"), unavailable=unavailable)


def test_two_queries_that_miss_one_wording_each_keep_both_reasons(monkeypatch):
    monkeypatch.setattr(remote_search, "search_github", lambda query, _: ([], [f"{query}: 502"]))
    result = _query_result("split pdf")
    merge_notes(result, [_query_result("pdf cutter"), _query_result("split pdf")])
    reasons = {"github-search (1 variants)": "split pdf: 502; pdf cutter: 502"}
    assert json_view.build(result)["unavailable"] == reasons
    assert render.unavailable(result) == reasons
    assert render.reasons_of(result) == ["github-search (1 variants) unavailable"]
