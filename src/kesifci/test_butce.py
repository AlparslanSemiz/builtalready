"""Arama bütçesi (varsayılan): cümle ve alt sorgular toplam bütçeyi aşmaz, liste sonu düşer,
atlanan arama kayda yazılır; alt sorgu hafif, ecosyste.ms birleşimde bir kez."""

import json

import pytest

from omurga.kesif import butce
from omurga.kesif import kaynaklari as kk
from omurga.kesif import once_var_mi as ovm
from omurga.kesif.kurallar import siralama

CUMLE = "I need a tool that watches my disk space and warns me on slack when it fills up"


def test_paylar(monkeypatch):
    for toplam, beklenen in ((4, (1, 1)), (6, (3, 1)), (8, (2, 2)), (12, (3, 3)), (16, (4, 4))):
        ozgun, alt = butce.paylar(toplam)
        assert (ozgun, alt) == beklenen
        assert ozgun + butce.ALT_AZAMI * alt <= max(toplam, 4)
    monkeypatch.setattr(butce, "BUTCE", 12)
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
    with butce.kayit() as kayit:
        kk.github_ara(CUMLE)
    tam = siralama.varyantlar(CUMLE, kk.sozluk())
    assert len(aranan) == butce.paylar(8)[0] < len(tam)
    assert sorted(kayit["kullanilan"]) == sorted(aranan)  # eşzamanlı: sıra serbest
    assert len(kayit["atlanan"]) == len(tam) - len(aranan)
    assert all(a.endswith(" · bütçe") for a in kayit["atlanan"])
    assert butce.ozet(kayit).endswith(f"atlandı ({len(kayit['atlanan'])} bütçe)")


def test_alt_sorgu_hafif():
    with butce.alt_sorgular(["disk usage"]):
        assert butce.hafif("disk usage") and not butce.hafif(CUMLE)
    assert not butce.hafif("disk usage")


def test_ekosistem_birlesimde_bir_kez_alt_sorgu_komsu_taramaz(bos_ag, monkeypatch):
    oneri = {"queries": ["disk usage alert", "disk space monitor"], "names": []}
    monkeypatch.setattr(ovm.km, "oneri", lambda s, sor=None: ovm.km.Cevap(oneri, "", "codex", []))
    cagri, komsu = [], []
    monkeypatch.setattr(ovm.zg, "ekosistem", lambda adaylar, notlar: cagri.append(1))
    monkeypatch.setattr(ovm.kc, "komsu_tara", lambda *a: komsu.append(1) or [])
    ovm.tara(CUMLE)
    assert len(cagri) == 2  # özgün tarama + birleşimde bir kez; alt sorgu hafif
    assert len(komsu) == 1  # alt sorgular komşu konu taramaz (README de okumaz)


def test_arama_sayisi_tabloda(bos_ag):
    sonuc = ovm.tara("disk usage")
    assert sonuc["arama"]["kullanilan"] and "GitHub araması: " in ovm.tablo(sonuc)


def test_modelle_kosan_kisa_sorgu_butceyi_alt_sorgularla_paylasir(modelli, monkeypatch):
    """Kısa sorgu modelsizken bütün bütçeyi kullanır; modelle koşarken özgün payına iner, yoksa
    toplam arama bütçenin üstüne çıkardı (arama hakkı dakikada 30)."""
    assert butce.varyant_payi("find duplicate files", 3) == butce.BUTCE
    paylar = []

    def genislet(sorgu, tek, on):
        paylar.append(butce.varyant_payi(sorgu, 3))
        raise InterruptedError

    monkeypatch.setattr(ovm.km, "genislet", genislet)
    with pytest.raises(InterruptedError):
        ovm.tara("find duplicate files")
    assert paylar == [butce.paylar(butce.BUTCE)[0]] and paylar[0] < butce.BUTCE
    assert butce.varyant_payi("find duplicate files", 3) == butce.BUTCE  # blok bitince geri
