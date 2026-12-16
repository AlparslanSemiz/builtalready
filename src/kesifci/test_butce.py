"""Arama bütçesi deney kolu: kapalıyken davranış aynı (8 varyant), açıkken cümle ve alt sorgular
toplam bütçeyi aşmaz, liste sonu düşer, atlanan arama kayda yazılır; tek zenginleştirme ve
süre kapısı ürün yoluna bağlı."""

import json
import time

import pytest

from omurga.kesif import butce, kota, onbellek
from omurga.kesif import kaynaklari as kk
from omurga.kesif import once_var_mi as ovm
from omurga.kesif.kurallar import siralama

CUMLE = "I need a tool that watches my disk space and warns me on slack when it fills up"


def test_kapaliyken_varsayilan_acikken_paylar(monkeypatch):
    monkeypatch.delenv(butce.ANAHTAR, raising=False)
    assert butce.varyant_payi(CUMLE, 9) == butce.VARSAYILAN
    monkeypatch.setenv(butce.ANAHTAR, "abc")  # biçim dışı: kapalı
    assert butce.butce() is None
    for toplam, beklenen in ((4, (1, 1)), (6, (3, 1)), (8, (2, 2)), (12, (3, 3)), (16, (4, 4))):
        ozgun, alt = butce.paylar(toplam)
        assert (ozgun, alt) == beklenen
        assert ozgun + butce.ALT_AZAMI * alt <= max(toplam, 4)
    monkeypatch.setenv(butce.ANAHTAR, "12")
    assert butce.varyant_payi(CUMLE, 9) == 3 and butce.varyant_payi("disk usage", 2) == 8
    with butce.alt_sorgular(["disk usage"]):
        assert butce.varyant_payi("disk usage", 2) == 3
    assert butce.varyant_payi("disk usage", 2) == 8  # blok bitince pay silinir


def test_sec_liste_sonunu_duser():
    v = [("a b", None), ("a b" + siralama.README, "stars"), ("topic:a-b", "stars"), ("a", "stars")]
    assert butce.sec(v, 2) == (v[:2], v[2:]) and butce.sec(v, 9) == (v, [])


def test_github_ara_butceyi_asmaz_atlanani_kaydeder(monkeypatch):
    aranan = []

    def sahte(yol, parametre=None, ham=False):
        aranan.append((parametre or {})["q"])
        return json.dumps({"items": []})

    monkeypatch.setattr(kk, "github", sahte)
    monkeypatch.setenv(butce.ANAHTAR, "8")
    with butce.kayit() as kayit:
        kk.github_ara(CUMLE)
    tam = siralama.varyantlar(CUMLE, kk.sozluk())
    assert len(aranan) == butce.paylar(8)[0] < len(tam)
    assert sorted(kayit["kullanilan"]) == sorted(aranan)  # eşzamanlı: sıra serbest
    assert len(kayit["atlanan"]) == len(tam) - len(aranan)
    assert all(a.endswith(" · bütçe") for a in kayit["atlanan"])
    assert butce.ozet(kayit).endswith(f"atlandı ({len(kayit['atlanan'])} bütçe)")
    monkeypatch.delenv(butce.ANAHTAR)
    aranan.clear()
    kk.github_ara(CUMLE)  # kapalı: bütün varyantlar
    assert len(aranan) == len(tam)


def test_tek_zenginlestirmede_alt_sorgu_hafif(monkeypatch):
    monkeypatch.delenv(butce.TEK_ZENGIN, raising=False)
    with butce.alt_sorgular(["disk usage"]):
        assert not butce.hafif("disk usage")
    monkeypatch.setenv(butce.TEK_ZENGIN, "1")
    with butce.alt_sorgular(["disk usage"]):
        assert butce.hafif("disk usage") and not butce.hafif(CUMLE)
    assert not butce.hafif("disk usage")


def test_tek_zenginlestirmede_ekosistem_birlesimde_bir_kez(bos_ag, monkeypatch):
    oneri = {"queries": ["disk usage alert", "disk space monitor"], "names": []}
    monkeypatch.setattr(ovm.km, "oneri", lambda s, sor=None: (oneri, ""))
    cagri, komsu = [], []
    monkeypatch.setattr(ovm.zg, "ekosistem", lambda adaylar, notlar: cagri.append(1))
    monkeypatch.setattr(ovm.kc, "komsu_tara", lambda *a: komsu.append(1) or [])
    monkeypatch.delenv(butce.TEK_ZENGIN, raising=False)
    ovm.tara(CUMLE)
    assert len(cagri) == len(komsu) == 3  # kapalı: özgün ve her alt sorgu ayrı zenginleşir
    cagri.clear()
    komsu.clear()
    monkeypatch.setenv(butce.TEK_ZENGIN, "1")
    ovm.tara(CUMLE)
    assert len(cagri) == 2  # özgün tarama + birleşimde bir kez; alt sorgu hafif
    assert len(komsu) == 1  # alt sorgular komşu konu taramaz (README de okumaz)


def test_arama_kota_kapisindan_gecer_obur_okuma_gecmez(monkeypatch):
    gecen = []
    monkeypatch.setattr(onbellek._dis, "github", lambda yol, *a: gecen.append(yol) or "{}")
    monkeypatch.setitem(kota.DURUM, "son_tarih", time.monotonic() - 1)  # süre doldu
    with pytest.raises(kota.Atlandi, match="süre"):
        onbellek.github("search/repositories", {"q": "x"})
    assert onbellek.github("repos/a/b") == "{}" and gecen == ["repos/a/b"]


def test_butce_acikken_arama_sayisi_tabloda_kapaliyken_cikti_ayni(bos_ag, monkeypatch):
    monkeypatch.delenv(butce.ANAHTAR, raising=False)
    assert "arama" not in ovm.tara("disk usage")
    monkeypatch.setenv(butce.ANAHTAR, "8")
    sonuc = ovm.tara("disk usage")
    assert sonuc["arama"]["kullanilan"] and "GitHub araması: " in ovm.tablo(sonuc)
