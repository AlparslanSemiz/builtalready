"""Ölçüm belirsizliği (saf): Wilson aralığı, MRR@10, kesin McNemar bilinen değerlerle."""

import pytest

from omurga.kesif.kurallar import istatistik


@pytest.mark.parametrize(
    ("x", "n", "alt", "ust"),
    [(17, 20, 0.640, 0.948), (12, 20, 0.387, 0.781), (5, 20, 0.112, 0.469), (0, 10, 0.0, 0.278),
     (10, 10, 0.722, 1.0)],
)  # fmt: skip
def test_wilson_bilinen_aralik(x, n, alt, ust):
    assert istatistik.wilson(x, n) == pytest.approx((alt, ust), abs=1e-3)
    assert istatistik.wilson(0, 0) == (0.0, 1.0)


def test_mrr_ilk_on_disi_sifir():
    assert istatistik.mrr([1, 2, None, 11], 4) == pytest.approx((1 + 0.5) / 4)
    assert istatistik.mrr([], 0) == 0.0


@pytest.mark.parametrize(
    ("a", "b", "p"), [(0, 2, 0.5), (1, 1, 1.0), (0, 0, 1.0), (0, 6, 0.03125), (2, 10, 0.0386)]
)
def test_kesin_mcnemar(a, b, p):
    assert istatistik.mcnemar(a, b) == pytest.approx(p, abs=1e-4)
    assert istatistik.mcnemar(b, a) == pytest.approx(p, abs=1e-4)
