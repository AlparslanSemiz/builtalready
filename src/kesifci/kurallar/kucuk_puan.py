"""Küçük araç puanı (saf; sahibin 16.12 yönergesi, I-409): yıldızsız listelerde (ana ve taze
katalog) yıldız yerine içerik, kalite ve güncellik. İçerik asıl ağırlıktır: listenin bm25 sırası
ve sorgu terimlerinin kaçının karşılandığı (`siralama.ilgi`: ad, açıklama, konu). Kalite yalnız
dosyada olan alanlardan: anlamlı açıklama (≥ 3 sözcük), lisans, konu, arşivli değil (fork zaten
katalogda yok). Güncellik son itmenin KATALOĞUN donma tarihine göre yaşından: 1 yıla dek ceza
yok, 3 yılda `ESKI` çarpanına iner (bitmiş küçük araç elenmez, geride kalır). Arşivli ya da 3+
yıl itilmemiş aday her kipte `ESKI` ile geriye alınır. Yaş (doğum) sırayı değiştirmez; yıldız
yalnız eşitlik bozar. Sabitler tek tabloda (`AGIRLIK`)."""

from collections.abc import Sequence
from datetime import date

from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.temel import Aday

AGIRLIK = {"sira": 0.5, "kalite": 0.3, "guncellik": 1.0}  # içerik = sira·sıra + (1−sira)·kapsam
ESKI, YIL = 0.5, 365.25  # 3+ yıl itilmemiş ya da arşivli adayın çarpanı


def yas_yil(aday: Aday, donma: date) -> float | None:
    """Son itmenin donma tarihine göre yaşı (yıl); tarih yoksa ya da bozuksa None."""
    try:
        itme = date.fromisoformat(str(aday.get("katalog", {}).get("son_itme", ""))[:10])
    except ValueError:
        return None
    return max(0.0, (donma - itme).days / YIL)


def guncellik(aday: Aday, donma: date) -> float:
    """1 yıla dek 1; 1-3 yıl arası doğrusal `ESKI`'ye iner; tarih yoksa 1 (ceza uydurulmaz)."""
    yas = yas_yil(aday, donma)
    return 1.0 if yas is None or yas <= 1 else max(ESKI, 1 - (1 - ESKI) * (yas - 1) / 2)


def kalite(aday: Aday) -> float:
    """Dosyadaki alanlardan 0-1: açıklama ≥ 3 sözcük, lisans, konu, arşivli değil (eşit pay)."""
    katalog = aday.get("katalog", {})
    isaretler = (
        len(str(aday.get("aciklama") or "").split()) >= 3,
        katalog.get("lisans", "yok") != "yok",
        bool(aday.get("konular")),
        not katalog.get("arsiv"),
    )
    return sum(isaretler) / len(isaretler)


def puan(aday: Aday, sira: int, kumeler: Sequence[set[str]], donma: date) -> float:
    """İçerik × kalite payı × güncellik; arşivli ya da 3+ yıl itilmemişse ayrıca `ESKI`."""
    icerik = AGIRLIK["sira"] / sira + (1 - AGIRLIK["sira"]) * siralama.ilgi(aday, kumeler)
    yas = yas_yil(aday, donma)
    eski = aday.get("katalog", {}).get("arsiv") or (yas is not None and yas > 3)
    guncel = 1 - AGIRLIK["guncellik"] * (1 - guncellik(aday, donma))
    return icerik * (1 - AGIRLIK["kalite"] * (1 - kalite(aday))) * guncel * (ESKI if eski else 1)


def sirala(adaylar: list[Aday], kumeler: Sequence[set[str]], donma: date) -> list[Aday]:
    """Puana göre azalan; eşitlikte (yalnız orada) bayat yıldız."""
    puanli = [(puan(a, i, kumeler, donma), a) for i, a in enumerate(adaylar, 1)]
    return [a for _, a in sorted(puanli, key=lambda p: (-p[0], -_yildiz(p[1])))]


def _yildiz(aday: Aday) -> int:
    y = aday.get("katalog", {}).get("yildiz")
    return y if isinstance(y, int) else 0
