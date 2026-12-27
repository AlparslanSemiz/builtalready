"""Candidate row rules (pure): title search in awesome lists, merging candidates, package
summary."""

import pytest

from builtalready.core import candidate_rows
from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.texts import linked_tools, package_records
from tests import factories


def _row(title, description="", link="https://x.dev"):
    return f"- [{title}]({link}) - {description}"


@pytest.mark.parametrize("name", ["modernc.org/sqlite", "gopkg.in/yaml.v3", "k8s.io/api"])
def test_a_go_module_path_is_a_package_name_and_no_repository(name):
    assert not candidate_rows.is_repo(name) and candidate_rows.is_tool_name(name)


@pytest.mark.parametrize("name", ["odd-/tool", "-odd/tool", "team_corp/tool", "O2/node.js"])
def test_odd_owner_names_that_github_once_gave_are_repositories(name):
    assert candidate_rows.is_repo(name)


def test_list_search_skips_badges_and_weak_rows_and_stops_at_the_limit():
    swallowed = "\n".join(_row(f"secret scanner {i}") for i in range(7))
    assert len(linked_tools.search_list(swallowed, "secret scanner")) == 6
    readme = "\n".join(
        [
            _row("Other tool", "a secret scanner"),  # the terms only in the description
            _row("!secret scanner badge"),  # a badge
            _row("secret helper"),  # one of three terms: the threshold is two
            _row("secret scanner tool"),
        ]
    )
    names = [a["name"] for a in linked_tools.search_list(readme, "secret scanner rotation")]
    assert names == ["secret scanner tool"]


def test_add_fills_an_unknown_none_value_with_a_new_value():
    candidates = {}
    candidate_rows.add_candidates(
        candidates, [candidate_rows.empty_candidate("o/a", "") | {"monthly_downloads": None}], "npm"
    )
    candidate_rows.add_candidates(
        candidates,
        [candidate_rows.empty_candidate("o/a", "") | {"monthly_downloads": 900}],
        "crates",
    )
    assert candidates["o/a"]["monthly_downloads"] == 900 and candidates["o/a"]["sources"] == [
        "npm",
        "crates",
    ]


def test_a_github_release_from_another_row_raises_the_release_date_at_once():
    kept = {"name": "o/a", "last_release": "2026-06-17", "github_release": "?"}
    candidate_rows.fill(
        kept, {"name": "o/a", "last_release": "2026-12-15", "github_release": "2026-12-15"}
    )
    assert (kept["last_release"], kept["github_release"]) == ("2026-12-15", "2026-12-15")


def test_package_summary_takes_the_newest_release_and_crate_monthly_downloads():
    packages = [{"latest_release_published_at": t} for t in ("2026-01-05T00", "2026-11-02T00", "?")]
    assert package_records.package_summary(packages)["last_release"] == "2026-11-02"
    crate = package_records.crate_candidate(
        {"name": "x", "recent_downloads": 30}, lambda _address: None
    )
    assert crate["monthly_downloads"] == 10


def test_the_texts_of_two_sources_are_joined_once():
    kept, other = (
        factories.candidate(text="tmux source code"),
        factories.candidate(text="multiplexer"),
    )
    candidate_rows.merge_texts(kept, other)
    candidate_rows.merge_texts(kept, other)
    assert kept.get("text") == "tmux source code multiplexer"


def test_a_measure_that_github_leaves_out_is_unknown_and_not_zero():
    row = candidate_rows.candidate_from_repo({"full_name": "o/r"})
    assert (row["stars"], row["open_issues"], row["last_push"]) == ("?", "?", "?")


def test_packages_of_one_name_in_two_registries_do_not_mix():
    npm = factories.candidate("same", sources=[], ecosystem="npm", text="for the browser")
    crate = factories.candidate("same", sources=[], ecosystem="cargo", text="for embedded")
    rows = {}
    candidate_rows.add_candidates(rows, [npm], "npm")
    candidate_rows.add_candidates(rows, [crate], "crates.io")
    assert rows["same"]["text"] == "for the browser" and rows["same"]["sources"] == ["npm"]


def test_one_repository_found_through_two_registries_stays_one_row():
    rows = {}
    for system in ("npm", "cargo"):
        row = factories.candidate("o/r", sources=[], ecosystem=system)
        candidate_rows.add_candidates(rows, [row], system)
    assert rows["o/r"]["sources"] == ["npm", "cargo"]


def test_a_private_repository_is_no_candidate_and_no_defect_of_the_page():
    """`gh` searches with the user's login, so GitHub returns private repositories too."""
    page = [{"full_name": "corp/secret", "private": True}, {"full_name": "o/r", "private": False}]
    good, broken = candidate_rows.repo_list(page)
    assert [(rank, row["name"]) for rank, row in good] == [(2, "o/r")] and broken == 0


def test_a_repository_of_another_github_server_is_no_candidate():
    """There "public" means visible inside the company."""
    link = "https://github.company.example/payments/ledger"
    with pytest.raises(candidate_rows.PrivateRepositoryError):
        candidate_rows.candidate_from_repo({"full_name": "payments/ledger", "html_url": link})


def test_merging_two_rows_of_one_tool_keeps_what_each_knows():
    kept = empty_candidate("o/a", "") | {"sources": ["catalog"], "awesome": 1, "recipes": ["tldr"]}
    other = empty_candidate("o/a", "") | {
        "sources": ["npm"], "monthly_downloads": 2_000_000, "packaged_in": ["debian"],
        "recipes": ["tldr", "debian"], "listed_in": 4, "ecosystem": "npm",
    }  # fmt: skip
    candidate_rows.merge_rows(kept, other)
    assert kept["monthly_downloads"] == 2_000_000 and kept["packaged_in"] == ["debian"]
    assert kept["recipes"] == ["tldr", "debian"] and kept["sources"] == ["catalog", "npm"]
    assert (kept["awesome"], kept["listed_in"], kept["ecosystem"]) == (1, 4, "npm")


def test_a_fork_names_its_original():
    fork = {"full_name": "o/zod", "fork": True, "parent": {"full_name": "colinhacks/zod"}}
    assert candidate_rows.candidate_from_repo(fork)["fork_of"] == "colinhacks/zod"
    assert "fork_of" not in candidate_rows.candidate_from_repo(
        {"full_name": "o/zod", "fork": False}
    )
