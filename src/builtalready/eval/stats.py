"""Measurement uncertainty on a small sample (pure, standard library only).

The Wilson 95 % interval for a rate, MRR@10, and the exact McNemar test for the paired comparison
of two runs (two-sided binomial test on the counts of questions that hit in only one run)."""

import math
from collections.abc import Iterable

Z95 = 1.959963984540054  # 97.5th percentile of the standard normal


def wilson(hits: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Return the Wilson score interval (lower, upper) of `hits`/`n`; (0, 1) if `n` is 0."""
    if n <= 0:
        return 0.0, 1.0
    p, z2 = hits / n, z * z
    central = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, central - half), min(1.0, central + half)


def mrr(ranks: Iterable[int | None], n: int, first: int = 10) -> float:
    """Return the mean reciprocal rank (MRR@`first`): 1/rank for a rank in the top `first`, else 0.

    `n` is the denominator."""
    total = sum(1 / rank for rank in ranks if rank is not None and 0 < rank <= first)
    return total / n if n > 0 else 0.0


def mcnemar(only_a: int, only_b: int) -> float:
    """Return the exact two-sided McNemar p value.

    Over the `only_a + only_b` questions that disagree, it is twice the tail of the smaller side
    of the binomial (n, 1/2), at most 1. It is 1 if no question disagrees."""
    total = only_a + only_b
    if total == 0:
        return 1.0
    tail = sum(math.comb(total, i) for i in range(min(only_a, only_b) + 1))
    return min(1.0, 2 * tail / 2**total)
