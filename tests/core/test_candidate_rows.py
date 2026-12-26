"""Candidate row rules (pure): title search in awesome lists, merging candidates, package
summary."""

from builtalready.core import candidate_rows
from builtalready.core.texts import package_records


def _row(title, description="", link="https://x.dev"):
    return f"- [{title}]({link}) - {description}"


def test_list_search_skips_badges_and_weak_rows_and_stops_at_the_limit():
    swallowed = "\n".join(_row(f"secret scanner {i}") for i in range(7))
    assert len(candidate_rows.search_list(swallowed, "secret scanner")) == 6
    readme = "\n".join(
        [
            _row("Other tool", "a secret scanner"),  # the terms only in the description
            _row("!secret scanner badge"),  # a badge
            _row("secret helper"),  # one of three terms: the threshold is two
            _row("secret scanner tool"),
        ]
    )
    names = [a["name"] for a in candidate_rows.search_list(readme, "secret scanner rotation")]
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
