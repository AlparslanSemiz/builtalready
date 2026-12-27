"""Extra evidence of a tool with a short README: list description, home page, robots.txt and the
address filter."""

import time
from datetime import UTC, date, datetime

import pytest

from builtalready.core import candidate_rows
from builtalready.core.judgment import evidence, judging, verdict
from builtalready.infra import net
from builtalready.infra.net import Unavailable
from builtalready.llm import judge
from builtalready.sources import enrich, extra_evidence
from builtalready.sources.github import github_batch
from builtalready.sources.local import hub_index
from tests.fake_gh import node
from tests.llm.test_judge import result

PAGE = """<html><head><title>Wiki</title><style>.x{}</style>
<meta name="description" content="A simple wiki engine."></head><body><nav>Pricing</nav>
<p>All data is stored in <b>plain</b> text files.</p><p>No database is required.</p>
<script>var docker = 1</script></body></html>"""


def _candidate(**extra):
    return {"name": "o/wiki", "description": "wiki", "judge_readme": "See the site.",
            "homepage": "http://wiki.example/", **extra}  # fmt: skip


@pytest.fixture(name="network_fake")
def _fake_network(monkeypatch):
    pages: dict[str, str | Unavailable] = {"https://wiki.example/": PAGE}

    def read(address):
        if address not in pages:
            raise Unavailable("none", None, net.Http(404))
        if isinstance(answer := pages[address], Unavailable):
            raise answer
        return answer

    monkeypatch.setattr(extra_evidence.remote_search, "read_page", read)
    monkeypatch.setattr(hub_index, "is_enabled", lambda: False)
    return pages


def test_home_page_text_keeps_block_borders_and_drops_scripts_and_menus(network_fake):
    a = _candidate()
    assert extra_evidence.add([a], page=True) == 1
    text = a["extra_evidence"]
    assert "All data is stored in plain text files.. No database is required." in text
    assert text.startswith("Wiki. A simple wiki engine.")
    assert "docker" not in text and "Pricing" not in text and network_fake


def test_extra_evidence_proves_conditions_and_a_quote_cannot_span_two_sources(network_fake):
    a = _candidate()
    extra_evidence.add([a], page=True)
    condition = [{"kind": "job", "text": "wiki engine", "origin": "stated"},
             {"kind": "must_not", "text": "requires a database", "origin": "stated"}]  # fmt: skip
    d = [{"c": 1, "s": "met", "q": "A simple wiki engine"},
         {"c": 2, "s": "met", "q": "No database is required"}]  # fmt: skip
    assert judging.proven(a, condition, d) == {1: "met", 2: "met"}
    assert (
        judging.proven(_candidate(), condition, d) == {1: "unknown", 2: "unknown"} and network_fake
    )
    v = judging.candidate_data(a)
    text = evidence.text(v["readme"], v["homepage_and_lists"])
    assert evidence.is_valid("A simple wiki engine", text)
    assert not evidence.is_valid("See the site Wiki A simple wiki", text)
    # a negation does not cross the fragment border either
    limit = evidence.text("backup tool", "without config")
    assert not evidence.is_valid("backup tool without", limit)


def test_the_page_is_not_read_in_a_quick_run_with_a_long_readme_or_without_permission(
    network_fake,
):
    fast, long, denied = (
        _candidate(),
        _candidate(judge_readme="x" * extra_evidence.SHORT),
        _candidate(),
    )
    extra_evidence.add([fast], page=False)
    extra_evidence.add([long], page=True)
    assert fast["extra_evidence"] == "" and "extra_evidence" not in long
    # the prompt does not change without extra evidence
    assert "homepage_and_lists" not in judging.candidate_data(fast)
    network_fake["https://wiki.example/robots.txt"] = "User-agent: *\nDisallow: /"
    extra_evidence.add([denied], page=True)
    assert denied["extra_evidence"] == ""
    network_fake["https://wiki.example/robots.txt"] = Unavailable("500", None, net.Http(500))
    extra_evidence.add([denied], page=True)
    assert denied["extra_evidence"] == ""  # robots.txt unreadable: no permission is assumed
    network_fake["https://wiki.example/robots.txt"] = Unavailable("429", None, net.Http(429))
    extra_evidence.add([denied], page=True)
    assert denied["extra_evidence"] == ""  # "too many requests" is no permission


@pytest.mark.parametrize("raw", [
    "https://127.0.0.1/", "https://[::1]/", "https://localhost/", "https://a.example:8443/",
    "https://u:p@a.example/", "https://github.com/o/wiki", "ftp://a.example/", "?", None,
])  # fmt: skip
def test_internal_addresses_users_and_github_are_not_read(raw):
    assert extra_evidence.address(raw) is None


def test_list_descriptions_are_unique_cut_to_a_limit_and_matched_in_lower_case(index, monkeypatch):
    assert hub_index.descriptions(["Restic/Restic", "o/missing"], index) == {
        "restic/restic": "fast backup"
    }
    monkeypatch.setattr(hub_index, "LIST_CHARS", 4)
    assert hub_index.descriptions(["restic/restic"], index) == {"restic/restic": "fast\nback"}
    monkeypatch.setattr(hub_index, "index_path", lambda: index)
    a = {"name": "restic/restic", "judge_readme": "short"}
    assert extra_evidence.add([a], page=False) == 1 and a["extra_evidence"] == "fast\nback"


def test_risk_names_a_new_or_unlicensed_repo_but_not_an_old_or_unknown_one():
    today = date(2026, 12, 16)
    new = {"name": "o/x", "license": "none", "stars": 40, "created": "2026-12-14"}
    assert verdict.risks(new, today) == ["no license detected", "2-day-old repository"]
    # half a year old: not new
    assert verdict.risks({"name": "o/x", "created": "2026-06-19"}, today) == []
    alpha = {"name": "o/x", "description": "Recipes. **Merran is in alpha**"}
    assert verdict.risks(alpha, today) == ["calls itself alpha"]
    assert verdict.risks({"name": "o/x"}, today, "Greek letters: alpha, beta") == []
    assert verdict.risks({"name": "o/x"}, today) == []


def test_the_home_page_address_travels_from_github_to_the_judge_prompt_and_the_risk(
    network_fake, with_model, monkeypatch
):
    """End to end: GraphQL node, live row, `enrich.refresh`, README read, prompt and risk note."""
    today = datetime.now(UTC).date().isoformat()
    r = node("o/wiki", homepageUrl="http://wiki.example", createdAt=today, licenseInfo=None)
    r["primaryLanguage"] = None  # so no registry is asked for its packages
    live = candidate_rows.candidate_from_repo(github_batch.rest_shape(r))
    monkeypatch.setattr(enrich, "_live", lambda name: live if name == "o/wiki" else None)
    monkeypatch.setattr(enrich.github_batch, "prefetch", lambda names: set())
    monkeypatch.setattr(judge.remote_search, "read_github", lambda *a, **k: "See the site.")
    s = result() | {"name_guesses": {}}
    s["candidates"] = [{"name": "o/wiki", "description": "wiki", "sources": ["catalog"]}]
    enrich.refresh(s)
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return {"items": [{"id": 1, "checks": [], "why": "-"}]}

    judge.evaluate(s, ask, deep=True)
    assert "No database is required." in prompts[0] and network_fake
    risk = s["judge"]["details"]["risks"]
    assert "no license detected" in risk and risk[-1] == "0-day-old repository"


@pytest.mark.parametrize(
    ("readme", "link"),
    [
        (
            "[CI](https://ci.example/x) [Site](https://docs.tool.example/en)",
            "https://docs.tool.example/en",
        ),
        ("[Read the docs](https://tool.example/guide)", "https://tool.example/guide"),
        ("[x](https://tool.readthedocs.io)", "https://tool.readthedocs.io"),
        ("[Documentation](https://github.com/o/a/wiki) [Docker](https://hub.example)", None),
    ],
)
def test_the_documentation_link_of_a_readme(readme, link):
    assert extra_evidence.docs_link(readme) == link


def test_documentation_site_and_home_page_count_when_the_repository_has_no_page(
    network_fake, monkeypatch
):
    """Seen in a real run: that Gitea is light stands only on docs.gitea.com, which its README links
    to; it was ninth behind tools with three stars."""
    files = {"o/wiki": {}, "o/own": {"docs/index.md": "own page"}}
    monkeypatch.setattr(extra_evidence.github_files, "read_files", lambda *_: files)
    network_fake["https://docs.wiki.example/"] = "<p>" + "x " * 2000 + "</p><p>Runs on a Pi.</p>"
    candidates = [_candidate(), _candidate(name="o/own")]
    readmes = {"o/wiki": "[Docs](https://docs.wiki.example/)", "o/own": "[Docs](https://d.example)"}
    texts = extra_evidence.documentation(candidates, readmes)
    assert texts["o/own"] == "own page"
    assert "Runs on a Pi." in texts["o/wiki"] and "A simple wiki engine." in texts["o/wiki"]


def test_links_without_an_end_take_linear_time():
    def seconds(count):
        start = time.perf_counter()
        extra_evidence.docs_link("[](https://" * count)
        return time.perf_counter() - start

    assert min(seconds(40_000) for _ in range(3)) < 1.5  # 440 KB took two minutes


def test_a_template_address_is_no_page_and_no_error():
    readme = "[Documentation](https://[your-domain]/docs) [Documentation](https://docs.x.example/)"
    assert extra_evidence.docs_link(readme) == "https://docs.x.example/"
    assert extra_evidence.homepage("https://[your-domain]") == ""
