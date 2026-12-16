"""Küçük örneklemde ölçüm belirsizliği (saf, yalnız standart kütüphane; `once-var-mi --sinav`):
oran için Wilson %95 aralığı, MRR@10 ve iki koşunun eşli karşılaştırması için kesin McNemar
sınaması (yalnız bir koşuda isabet eden soru sayılarıyla iki yönlü binom)."""

import math
from collections.abc import Iterable

Z95 = 1.959963984540054  # standart normalin %97,5 yüzdeliği


def wilson(isabet: int, n: int, z: float = Z95) -> tuple[float, float]:
    """`isabet`/`n` oranının Wilson skor aralığı (alt, üst); `n` 0 ise (0, 1)."""
    if n <= 0:
        return 0.0, 1.0
    p, z2 = isabet / n, z * z
    merkez = (p + z2 / (2 * n)) / (1 + z2 / n)
    yari = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, merkez - yari), min(1.0, merkez + yari)


def mrr(siralar: Iterable[int | None], n: int, ilk: int = 10) -> float:
    """Ortalama karşılıklı sıra (MRR@`ilk`): ilk `ilk` içinde sıranın tersi, yoksa 0; `n` payda."""
    toplam = sum(1 / s for s in siralar if s is not None and 0 < s <= ilk)
    return toplam / n if n > 0 else 0.0


def mcnemar(yalniz_a: int, yalniz_b: int) -> float:
    """Kesin McNemar p değeri (iki yönlü): uyuşmayan `yalniz_a + yalniz_b` soruda küçük tarafın
    binom(·, 1/2) kuyruğunun iki katı, en çok 1; uyuşmayan yoksa 1."""
    toplam = yalniz_a + yalniz_b
    if toplam == 0:
        return 1.0
    kuyruk = sum(math.comb(toplam, i) for i in range(min(yalniz_a, yalniz_b) + 1))
    return min(1.0, 2 * kuyruk / 2**toplam)
