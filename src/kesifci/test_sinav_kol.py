"""Sınavın taban kolları ve sayaçları (ağsız, sahte `tara` ve model önerisi): yalnız ad tabanı
arama hattına gitmez, katalog yoksa ölçülemez; yalnız sorgu tabanı ad tahmini katmaz; model
düşerse taban ölçülemez ve unutulunca yeniden sorulur; taze ve önbellekten cevap sayılır; denetim
kancası HTTPS, Codex ve öteki süreç çağrısını sayar."""

import subprocess
import sys

import pytest

from omurga.kesif import model as km
from omurga.kesif import sinav_kol
from omurga.kesif.kurallar import temel

CUMLE = "I need a secret tool that does many different useful things for me"


def aday(ad):
    return temel.bos_aday(ad, "") | {"kaynak": ["hn"]}


def tara_kaydi(cagrilar):
    def tara(metin, acik):
        cagrilar.append((metin, acik))
        adlar = {CUMLE: ["o/ozgun"], "q1": ["o/sorgu", "o/ozgun"]}.get(metin, [])
        return {"adaylar": [aday(a) for a in adlar], "taranamadi": {"npm": "429"} if metin == "q1"
                else {}, "bakilan_kaynaklar": ["hn"], "model": ""}  # fmt: skip

    return tara


@pytest.fixture
def oneri(monkeypatch):
    """Sahte model önerisi: ilk çağrılarda düşebilir (`dus`), taze istenince model sayacı artar."""
    durum = {"dus": 0, "sorulan": []}

    def sahte(metin, sor=None, taze=False):
        durum["sorulan"].append((metin, taze))
        if durum["dus"]:
            durum["dus"] -= 1
            raise km.ModelYok("codex koşmadı")
        if taze:
            durum["sayac"]["model"] += 1
        return {"queries": ["q1"], "names": ["ad1", "ad2"]}, ""

    monkeypatch.setattr(km, "oneri", sahte)
    return durum


def olcer(oneri, cagrilar, taze=False):
    oneri["sayac"] = sayac = {"https": 0, "gh": 0, "model": 0}
    return sinav_kol.Olcer(tara_kaydi(cagrilar), sayac, taze)


def test_yalniz_ad_aramasiz_katalog_sirasiyla_katalog_yoksa_olculemez(oneri, monkeypatch):
    cagrilar = []
    o = olcer(oneri, cagrilar)
    monkeypatch.setattr(sinav_kol.kc, "ad_coz", lambda adlar, kumeler: [aday("o/" + adlar[1])])
    assert [a["ad"] for a in o.sonuc("cumle-ad", CUMLE)["adaylar"]] == ["o/ad2"]
    assert cagrilar == []  # arama hattı yok
    monkeypatch.setattr(sinav_kol.kc, "ad_coz", lambda *_: (_ for _ in ()).throw(
        sinav_kol.Uygulanamaz("katalog dosyası bu makinede yok")))  # fmt: skip
    assert "katalog" in o.sonuc("cumle-ad", CUMLE)["taranamadi"]
    assert o.sonuc("cumle-ad", "kisa iki") == o.sonuc("kisa-kapali", "kisa iki")  # model görmez
    assert oneri["sorulan"] == [(CUMLE, False)]  # öneri soru başına bir kez


def test_yalniz_sorgu_ad_katmaz_ozgun_yarim_oy_taranamadi_birlesir(oneri):
    cagrilar = []
    sonuc = olcer(oneri, cagrilar).sonuc("cumle-sorgu", CUMLE)
    assert [a["ad"] for a in sonuc["adaylar"]] == ["o/ozgun", "o/sorgu"]  # 0,5/11 + 1/12 > 1/11
    assert sonuc["taranamadi"] == {"npm": "429"} and "model-ad" not in str(sonuc["adaylar"])
    assert sorted(cagrilar) == [(CUMLE, False), ("q1", False)]


def test_model_duserse_taban_olculemez_unutulunca_yeniden_sorulur_taze_sayilir(oneri):
    oneri["dus"] = 1
    o = olcer(oneri, [], taze=True)
    assert o.sonuc("cumle-sorgu", CUMLE)["taranamadi"] == {
        "model": "model yolu kullanılamadı: codex koşmadı"}  # fmt: skip
    o.sonuc("cumle-acik", CUMLE)
    o.unut(CUMLE)
    assert len(o.model_sonuclari()) == 1  # yeniden ölçümde model açık sonucu kaybolmaz
    assert o.sonuc("cumle-sorgu", CUMLE)["adaylar"]
    assert o.model_cevabi == {"taze": 1, "onbellek": 0, "dustu": 1}
    assert oneri["sorulan"] == [(CUMLE, True), (CUMLE, True)]


def test_cagri_sayaci_https_gh_codex_sayar_disinda_saymaz(tmp_path):
    def kos(*komut):
        with pytest.raises(OSError):
            subprocess.run([str(tmp_path / komut[0]), *komut[1:]], check=False)

    with sinav_kol.cagri_sayaci() as sayac:
        sys.audit("urllib.Request", "https://x.invalid", None, {}, "GET")
        kos("gh", "api")
        kos("codex", "exec")
        kos("sudo", "-n", "-u", "mufettis-codex", "/x")
        kos("git", "status")
    assert sayac == {"https": 1, "surec": 2, "model": 2}  # gh ve git: öteki süreç
    sys.audit("urllib.Request", "https://x.invalid", None, {}, "GET")
    assert sayac["https"] == 1  # blok dışında sayılmaz
