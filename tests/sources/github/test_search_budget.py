"""Search budget (the default): the sentence and its sub-queries together stay within the budget,
the end of the list drops, a skipped search is recorded; a sub-query is light, and ecosyste.ms
runs once in the merge."""

import json

import pytest

from builtalready.cli import find
from builtalready.core.need import search_terms, spec_rules
from builtalready.infra import net
from builtalready.llm import expansion
from builtalready.search import one_query, pipeline
from builtalready.sources import remote_search
from builtalready.sources.github import search_budget
from tests.fake_web import NEED

SENTENCE = "I need a tool that watches my disk space and warns me on slack when it fills up"


def test_shares(monkeypatch):
    for total, expected in ((4, (1, 1)), (6, (3, 1)), (8, (2, 2)), (12, (3, 3)), (16, (4, 4))):
        original, lower = search_budget.shares(total)
        assert (original, lower) == expected
        assert original + search_budget.SUB_MAX * lower <= max(total, 4)
    monkeypatch.setattr(search_budget, "BUDGET", 12)
    assert (
        search_budget.variant_share(SENTENCE, 9) == 3
        and search_budget.variant_share("disk usage", 2) == 8
    )
    with search_budget.sub_queries(["disk usage"]):
        assert search_budget.variant_share("disk usage", 2) == 3
    # the share is removed when the block ends
    assert search_budget.variant_share("disk usage", 2) == 8


def test_select_drops_the_end_of_the_list():
    v = [
        ("a b", None),
        ("a b" + search_terms.README, "stars"),
        ("topic:a-b", "stars"),
        ("a", "stars"),
    ]
    assert search_budget.select(v, 2) == (v[:2], v[2:]) and search_budget.select(v, 9) == (v, [])


def test_github_search_stays_within_the_budget_and_records_the_skipped(monkeypatch):
    wanted = []

    def fake(path, param=None, raw=False):
        wanted.append((param or {})["q"])
        return json.dumps({"items": []})

    monkeypatch.setattr(remote_search, "github", fake)
    with search_budget.record() as record:
        remote_search.search_github(SENTENCE)
    full = search_terms.variants(SENTENCE, remote_search.dictionary())
    assert len(wanted) == search_budget.shares(8)[0] < len(full)
    assert sorted(record["used"]) == sorted(wanted)  # concurrent: the order is free
    assert len(record["skipped"]) == len(full) - len(wanted)
    assert all(a.endswith(" · budget") for a in record["skipped"])
    assert f"{len(record['skipped'])} more wordings left out" in search_budget.summary(record)


def test_a_sub_query_is_light():
    with search_budget.sub_queries(["disk usage"]):
        assert search_budget.is_light("disk usage") and not search_budget.is_light(SENTENCE)
    assert not search_budget.is_light("disk usage")


def test_ecosystem_runs_once_in_the_merge_and_sub_queries_skip_neighbors(
    empty_network, monkeypatch
):
    suggestion = {"queries": ["disk usage alert", "disk space monitor"], "names": []}
    monkeypatch.setattr(
        pipeline.expansion,
        "suggest",
        lambda s, ask=None: pipeline.expansion.Answer(suggestion, "", "codex", []),
    )
    call, neighbor = [], []
    monkeypatch.setattr(
        pipeline.ecosystems, "add_package_facts", lambda candidates, notes: call.append(1)
    )
    monkeypatch.setattr(one_query.neighbors, "scan_neighbors", lambda *a: neighbor.append(1) or [])
    pipeline.scan(SENTENCE)
    assert len(call) == 2  # the original scan plus once in the merge; a sub-query is light
    assert len(neighbor) == 1  # sub-queries do not scan neighbor topics (and do not read READMEs)


def test_the_search_count_is_in_the_table(empty_network):
    result = pipeline.scan("disk usage")
    assert result["searches"]["used"] and "GitHub searches: " in find.table(result)


def test_a_short_query_with_the_model_shares_the_budget_with_the_sub_queries(
    with_model, monkeypatch, tmp_path
):
    """Without the model a short query uses the whole budget; with the model it drops to its own
    share, otherwise the total would exceed the budget (the search allowance is 30 a minute)."""
    assert search_budget.variant_share("find duplicate files", 3) == search_budget.BUDGET
    shares = []

    def expand(query, single, plan):
        shares.append(search_budget.variant_share(query, 3))
        raise InterruptedError

    monkeypatch.setattr(pipeline.expansion, "expand", expand)
    with pytest.raises(InterruptedError):
        pipeline.scan("find duplicate files")
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "no-catalog.db"))
    with pytest.raises(InterruptedError):
        pipeline.scan("find duplicate files")
    # with a local catalog half of the budget is enough
    assert shares == [search_budget.shares(search_budget.LOCAL_BUDGET)[0],
                      search_budget.shares(search_budget.BUDGET)[0]]  # fmt: skip
    # back to the full budget after the block
    assert search_budget.variant_share("find duplicate files", 3) == search_budget.BUDGET


def test_the_skipped_searches_of_the_open_record_are_counted():
    assert search_budget.skipped_count() == 0
    with search_budget.record():
        search_budget.write("skipped", "a · budget")
        search_budget.write("used", "b")
        assert search_budget.skipped_count() == 1


def test_a_query_that_github_refuses_in_every_form_is_not_a_search_without_results(monkeypatch):
    def refuse(*_, **__):
        raise net.NotApplicable("HTTP 422")

    monkeypatch.setattr(remote_search, "read_github", refuse)
    with pytest.raises(net.NotApplicable, match="no form of this query"):
        remote_search.search_github("disk usage")


@pytest.mark.usefixtures("with_model", "fixed_sources")
@pytest.mark.parametrize("need", [NEED, f"{NEED} without docker", "PDF Seiten trennen"])
def test_a_need_with_a_spec_stays_within_the_budget_on_the_wire(web, need):
    """The scan searches the need without its exclusions or in English: another text than the
    typed one, and it had the budget of a search without a model (11 requests instead of 4)."""
    suggestion = {"queries": ["pdf splitter", "pdf toolkit", "divide pdf"], "names": []}
    given = {**spec_rules.empty(), "job": "Split PDF pages"}
    pipeline.scan(need, model=expansion.ModelPlan(suggestion, given))
    searches = [r for r in web.requests if "/search/repositories" in str(r)]
    assert 0 < len(searches) <= search_budget.LOCAL_BUDGET
