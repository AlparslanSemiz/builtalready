"""Gömme kanalı (ağsız, sahte kodlayıcı): kurucu yalnız eksik satırları parça olarak yazar ve
kaldığı yerden sürer; arama yakın vektörü önce verir; paket ya da dizin yoksa kanal notla düşer,
derin olmayan koşu gömmeye hiç bakmaz."""

from typing import Any

import numpy as np
import pytest

from omurga.kesif import gomme, gomme_kur, kucuk
from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif._dis import Uygulanamaz

ASIL = gomme.kodlayici  # fikstür sahtesinden önce
SATIRLAR = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "a/pdfkes", "split pdf pages", None, 60, "mit", "Go", "2026-01-01", 0),
    (2, "b/resim", "resize images", None, 900, "mit", "Go", "2026-01-01", 0),
    (3, "c/kucuk", "too small", None, 10, "mit", "Go", "2026-01-01", 0),
]


def _kodla(metinler):
    """pdf geçen metin [1, 0], öteki [0, 1] (birim)."""
    return np.array([[1.0, 0.0] if "pdf" in m else [0.0, 1.0] for m in metinler], np.float32)


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    yol = tmp_path / "katalog.db"
    kur.yaz(yol, SATIRLAR, {}, {"kaynak": kc.ATIF})
    monkeypatch.setenv("LONCA_KATALOG", str(yol))
    monkeypatch.setattr(gomme, "kodlayici", lambda: _kodla)
    gomme.dizin.cache_clear()
    yield tmp_path / "gomme-en"
    gomme.dizin.cache_clear()


def test_kurucu_eksigi_gomer_kaldigi_yerden_surer(ortam):
    gomme_kur.main([])
    assert [p.name for p in ortam.glob("*.npz")] == ["p-0000.npz"]
    assert sorted(np.load(ortam / "p-0000.npz")["id"]) == [1, 2]  # eşik altı (10) girmez
    gomme_kur.main([])  # eksik yok: yeni parça yazılmaz
    assert len(list(ortam.glob("*.npz"))) == 1
    assert [a["ad"] for a in gomme.tara("pdf", 2)] == ["a/pdfkes", "b/resim"]


def test_paket_ya_da_dizin_yoksa_kanal_notla_duser(ortam, monkeypatch):
    with pytest.raises(Uygulanamaz, match="gömme dizini"):
        gomme.tara("pdf", 2)
    sonuc: dict[str, Any] = {"adaylar": [], "bakilan_kaynaklar": []}
    kucuk.kanallar("pdf", sonuc, derin=False)
    assert "uygulanamaz" not in sonuc  # hızlı kip gömmeye hiç bakmaz
    kucuk.kanallar("pdf", sonuc, derin=True)
    assert "gömme dizini" in sonuc["uygulanamaz"]["kanal gomme"]
    monkeypatch.setattr(gomme, "fastembed", None)
    with pytest.raises(Uygulanamaz, match="paketi kurulu değil"):
        ASIL.__wrapped__()  # önbelleksiz gerçek kodlayıcı
