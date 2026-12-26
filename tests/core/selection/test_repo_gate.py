"""The gate for a repository that only GitHub knows: not archived, 10 stars, 50 stars or a push in
two years, and a fork only if it continues its parent."""

from datetime import date

from builtalready.core.selection.repo_gate import not_found, refusal

TODAY = date(2026, 12, 18)
OLD, RECENT = "2020-01-01T00:00:00Z", "2026-06-01T00:00:00Z"
REPO = {"stargazers_count": 60, "pushed_at": OLD, "archived": False, "fork": False}


def test_each_condition_of_the_gate():
    assert refusal(REPO, TODAY) is None  # 50 stars or more: an old push is no reason
    assert refusal(REPO | {"archived": True}, TODAY) == "archived"
    assert refusal(REPO | {"stargazers_count": 9, "pushed_at": RECENT}, TODAY) == "under 10 stars"
    assert refusal(REPO | {"stargazers_count": "?"}, TODAY) == "under 10 stars"  # unknown
    small = REPO | {"stargazers_count": 10}
    assert refusal(small, TODAY) == "under 50 stars and no push in two years"
    assert refusal(small | {"pushed_at": None}, TODAY) == "under 50 stars and no push in two years"
    assert refusal(small | {"pushed_at": RECENT}, TODAY) is None


def test_a_fork_passes_only_if_it_continues_its_parent():
    fork = REPO | {"fork": True, "pushed_at": RECENT}
    behind = "a fork not pushed after its live parent"
    assert refusal(fork | {"parent": {"pushed_at": "2026-12-01T00:00:00Z"}}, TODAY) == behind
    assert refusal(fork | {"parent": {"pushed_at": RECENT}}, TODAY) == behind  # same time
    assert refusal(fork | {"parent": {"pushed_at": OLD}}, TODAY) is None  # pushed later
    archived = {"pushed_at": "2026-12-01T00:00:00Z", "archived": True}
    assert refusal(fork | {"parent": archived}, TODAY) is None  # the parent is archived
    assert refusal(fork | {"parent": None}, TODAY) is None  # the parent is gone


def test_an_established_fork_passes_and_push_times_compare_as_instants():
    fork = REPO | {
        "fork": True,
        "pushed_at": RECENT,
        "parent": {"pushed_at": "2026-12-01T00:00:00Z"},
    }
    assert refusal(fork | {"stargazers_count": 500}, TODAY) is None  # established: 500 stars
    assert refusal(fork | {"stargazers_count": 499}, TODAY) is not None
    later = fork | {"pushed_at": "2026-12-01T00:00:00.500Z"}  # half a second after its parent
    assert refusal(later, TODAY) is None
    same = fork | {"pushed_at": "2026-12-01T01:00:00+01:00"}  # the same instant
    assert refusal(same, TODAY) == "a fork not pushed after its live parent"


def test_an_answer_without_errors_names_no_missing_repository():
    assert not_found(None) == set()
