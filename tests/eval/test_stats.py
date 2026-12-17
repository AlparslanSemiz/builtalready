"""Measurement uncertainty (pure): the Wilson interval, MRR@10 and the exact McNemar test against
known values."""

import pytest

from builtalready.eval import stats


@pytest.mark.parametrize(
    ("hits", "n", "lower", "upper"),
    [
        (17, 20, 0.640, 0.948),
        (12, 20, 0.387, 0.781),
        (5, 20, 0.112, 0.469),
        (0, 10, 0.0, 0.278),
        (10, 10, 0.722, 1.0),
    ],
)
def test_wilson_known_interval(hits, n, lower, upper):
    assert stats.wilson(hits, n) == pytest.approx((lower, upper), abs=1e-3)
    assert stats.wilson(0, 0) == (0.0, 1.0)


def test_mrr_counts_only_ranks_inside_the_cutoff():
    assert stats.mrr([1, 2, None, 11], 4) == pytest.approx((1 + 0.5) / 4)
    assert stats.mrr([], 0) == 0.0


@pytest.mark.parametrize(
    ("a", "b", "p"), [(0, 2, 0.5), (1, 1, 1.0), (0, 0, 1.0), (0, 6, 0.03125), (2, 10, 0.0386)]
)
def test_exact_mcnemar_matches_known_values_in_both_directions(a, b, p):
    assert stats.mcnemar(a, b) == pytest.approx(p, abs=1e-4)
    assert stats.mcnemar(b, a) == pytest.approx(p, abs=1e-4)
