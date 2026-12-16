"""Gömme kanalı (ağsız, sahte kodlayıcı): kurucu yalnız eksik satırları parça olarak yazar ve
kaldığı yerden sürer; arama yakın vektörü önce verir; paket ya da dizin yoksa kanal notla düşer,
derin olmayan koşu gömmeye hiç bakmaz."""

import sys
from typing import Any

import numpy as np
import pytest

from omurga.kesif import gomme, gomme_kur, kucuk
from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import kaynak_yuva as ky
from omurga.kesif._dis import Uygulanamaz, calistir

ASIL = gomme.kodlayici  # fikstür sahtesinden önce
SATIRLAR = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "a/pdfkes", "split pdf pages", None, 60, "mit", "Go", "2026-01-01", 0),
    (2, "b/resim", "resize images", None, 900, "mit", "Go", "2026-01-01", 0),
    (3, "c/kucuk", "too small", None, 10, "mit", "Go", "2026-01-01", 0),
]


def _adlar(adaylar):
    return [a["ad"] for a in adaylar]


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


def test_dizin_yoksa_kanal_kapali_paket_yoksa_kodlayici_duser(ortam, monkeypatch):
    with pytest.raises(Uygulanamaz, match="gömme dizini"):
        gomme.tara("pdf", 2)
    notlar: dict[str, str] = {}
    assert "gomme" not in kucuk.kanallar("pdf", notlar, derin=True)  # dizin yok: kanal kapalı
    gomme_kur.main([])
    assert "gomme" not in kucuk.kanallar("pdf", notlar, derin=False)  # hızlı kip hiç bakmaz
    assert _adlar(kucuk.kanallar("pdf", notlar, derin=True)["gomme"])[0] == "a/pdfkes"
    assert notlar == {}
    monkeypatch.setitem(sys.modules, "fastembed", None)  # içe alma `ImportError` verir
    with pytest.raises(Uygulanamaz, match="paketi kurulu değil"):
        ASIL.__wrapped__()  # önbelleksiz gerçek kodlayıcı


def test_numpy_yoksa_kanal_notla_duser_urun_bozulmaz(ortam, monkeypatch):
    """numpy kilitli çalışma bağımlılığı değil: yoksa gömme kanalı notla düşer, derin koşu sürer."""
    gomme_kur.main([])
    monkeypatch.setitem(sys.modules, "numpy", None)
    gomme.dizin.cache_clear()
    sonuc: dict[str, Any] = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    ky.ekle(sonuc, "pdf", "derin")
    assert "paketi kurulu değil" in sonuc["uygulanamaz"]["kanal gomme"]
    assert sonuc["kanal_havuz"] == ["a/pdfkes"]  # yıldızsız katalog kanalı sürer (yalnız havuz)


def test_hizli_kip_gomme_paketlerini_yuklemez():
    """Komutun kendisi içe alınınca numpy ve fastembed yüklenmez: paket kuruluyken de hızlı arama
    açılışta yavaşlamaz."""
    kod = (
        "import sys, omurga.kesif.once_var_mi; "
        "print([m for m in ('numpy', 'fastembed') if m in sys.modules])"
    )
    assert calistir([sys.executable, "-c", kod], zaman_asimi=60).strip() == "[]"
