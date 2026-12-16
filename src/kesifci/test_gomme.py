"""Gömme kanalı (ağsız, sahte kodlayıcı): kurucu yalnız eksik satırları parça olarak yazar ve
kaldığı yerden sürer; arama yakın vektörü önce verir; paket ya da dizin yoksa kanal notla düşer,
derin olmayan koşu gömmeye hiç bakmaz."""

import json
import sys
from typing import Any

import numpy as np
import pytest

from omurga.kesif import gomme, gomme_ara, gomme_kur, kucuk
from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import kaynak_yuva as ky
from omurga.kesif._dis import Hata, Uygulanamaz, ZamanAsimi, calistir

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


def _surec(komut, zaman_asimi):
    """Ayrı sürecin yerine aynı süreçte `gomme_ara`; hatası süreç hatası gibi (stderr) döner."""
    assert komut[1:4] == ["-m", "omurga", "gomme-ara"]
    assert zaman_asimi == gomme.SURE
    try:
        return json.dumps(gomme_ara.ara(komut[-1], int(komut[4].removeprefix("--azami="))))
    except Uygulanamaz as hata:
        raise Hata(1, komut, stderr=f"uyarı\n{hata}\n") from hata


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    yol = tmp_path / "katalog.db"
    kur.yaz(yol, SATIRLAR, {}, {"kaynak": kc.ATIF})
    monkeypatch.setenv("LONCA_KATALOG", str(yol))
    monkeypatch.setattr(gomme_ara, "kodlayici", lambda: _kodla)
    monkeypatch.setattr(gomme, "calistir", _surec)
    gomme_ara.dizin.cache_clear()
    yield tmp_path / "gomme-en"
    gomme_ara.dizin.cache_clear()


def test_kurucu_eksigi_gomer_kaldigi_yerden_surer(ortam):
    gomme_kur.main([])
    assert [p.name for p in ortam.glob("*.npz")] == ["p-0000.npz"]
    assert sorted(np.load(ortam / "p-0000.npz")["id"]) == [1, 2]  # eşik altı (10) girmez
    gomme_kur.main([])  # eksik yok: yeni parça yazılmaz
    assert len(list(ortam.glob("*.npz"))) == 1
    assert [a["ad"] for a in gomme.tara("pdf", 2)] == ["a/pdfkes", "b/resim"]


def test_dizin_yoksa_kanal_kapali_yalniz_derinde_acik(ortam):
    with pytest.raises(Uygulanamaz, match="gömme dizini"):
        gomme.tara("pdf", 2)
    notlar: dict[str, str] = {}
    assert "gomme" not in kucuk.kanallar("pdf", notlar, derin=True)  # dizin yok: kanal kapalı
    gomme_kur.main([])
    assert "gomme" not in kucuk.kanallar("pdf", notlar, derin=False)  # hızlı kip hiç bakmaz
    assert _adlar(kucuk.kanallar("pdf", notlar, derin=True)["gomme"])[0] == "a/pdfkes"
    assert notlar == {}


def test_paket_yoksa_kanal_notla_duser_derin_kosu_surer(ortam, monkeypatch):
    """fastembed isteğe bağlı grupta: yoksa gömme kanalı nedeniyle düşer, öteki kanallar sürer."""
    gomme_kur.main([])
    monkeypatch.undo()
    monkeypatch.setenv("LONCA_KATALOG", str(ortam.parent / "katalog.db"))
    monkeypatch.setattr(gomme, "calistir", _surec)
    monkeypatch.setattr(gomme_ara, "fastembed", None)
    gomme_ara.kodlayici.cache_clear()
    sonuc: dict[str, Any] = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    ky.ekle(sonuc, "pdf", "derin")
    assert "paketi kurulu değil" in sonuc["uygulanamaz"]["kanal gomme"]
    assert sonuc["kanal_havuz"] == ["a/pdfkes"]  # yıldızsız katalog kanalı sürer (yalnız havuz)


def test_sure_dolarsa_ya_da_cevap_bozuksa_uygulanamaz(ortam, monkeypatch):
    def sure(komut, zaman_asimi):
        raise ZamanAsimi(komut, zaman_asimi)

    for sahte in (sure, lambda *_, **__: "bozuk"):
        monkeypatch.setattr(gomme, "calistir", sahte)
        with pytest.raises(Uygulanamaz, match="cevap vermedi"):
            gomme.ara("pdf", 2)


def test_gercek_surec_dizin_yoksa_nedeni_doner(monkeypatch, tmp_path):
    """Sahtesiz: alt süreç koşar, dizin yokluğu son stderr satırından okunur."""
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "katalog.db"))
    with pytest.raises(Uygulanamaz, match="gömme dizini bu makinede yok"):
        gomme.ara("pdf", 2)


def test_hizli_kip_gomme_paketlerini_yuklemez():
    """Komut içe alınınca numpy ve fastembed yüklenmez: paket kuruluyken de arama yavaşlamaz."""
    kod = (
        "import sys, omurga.kesif.once_var_mi; "
        "print([m for m in ('numpy', 'fastembed') if m in sys.modules])"
    )
    assert calistir([sys.executable, "-c", kod], zaman_asimi=60).strip() == "[]"
