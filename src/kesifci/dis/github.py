"""GitHub bağdaştırıcısı: `gh` çağrısı yalnız buradan geçer (omurga §2; `omurga/test_saflik.py`).
`KartDeposu` ve `KartAramasi` portlarını uygular; yanıtları `github_coz` (güven sınırı) yapılı
`Kart`'a ve PR verisine çevirir (kural katmanı serbest metin görmez). Mac'te (önek dolu) yalnız
`[deneme]` başlıklı kartlara yazar, PR hep taslaktır (alanlar/omurga-mvp.md §3 (a), prototip S5)."""

import shutil

from kesifci.dis.surec import calistir


def kurulu() -> bool:
    """`gh` bu makinede kurulu mu."""
    return shutil.which("gh") is not None


def gh(*arg: str, zaman_asimi: float | None = None, girdi: str | None = None) -> str:
    """gh'yi kabuksuz, liste argümanıyla çalıştırır, stdout döndürür."""
    return calistir(["gh", *arg], zaman_asimi, girdi)
