"""Sınavın taban kolları ve sayaçları (ağsız, sahte `tara` ve model önerisi): yalnız ad tabanı
arama hattına gitmez, katalog yoksa ölçülemez; yalnız sorgu tabanı ad tahmini katmaz; model
düşerse taban ölçülemez ve unutulunca yeniden sorulur; taze ve önbellekten cevap sayılır; denetim
kancası HTTPS, Codex ve öteki süreç çağrısını sayar."""

import sys

import pytest

from omurga.kesif import katalog as kc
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
        return km.Cevap({"queries": ["q1"], "names": ["ad1", "ad2"]}, "", "codex", [])

    monkeypatch.setattr(km, "oneri", sahte)
    return durum


def olcer(oneri, cagrilar, taze=False):
    oneri["sayac"] = sayac = {"https": 0, "gh": 0, "model": 0}
    return sinav_kol.Olcer(tara_kaydi(cagrilar), sayac, taze)


def test_yalniz_ad_aramasiz_katalog_sirasiyla_katalog_yoksa_olculemez(oneri, monkeypatch):
    cagrilar = []
    o = olcer(oneri, cagrilar)
    monkeypatch.setattr(kc, "ad_coz", lambda adlar, kumeler: [aday("o/" + adlar[1])])
    assert [a["ad"] for a in o.sonuc("cumle-ad", CUMLE)["adaylar"]] == ["o/ad2"]
    assert cagrilar == []  # arama hattı yok
    monkeypatch.setattr(kc, "ad_coz", lambda *_: (_ for _ in ()).throw(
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


def test_yalniz_sorgu_alt_sorguda_404_donen_depoyu_urun_gibi_suzer(oneri, monkeypatch):
    """Özgün listedeki depo alt sorgunun zenginleştirmesinde 404 döndü: ürün (`genislet`) gibi
    taban da onu çıkarır (ürün yolu `test_model`), yoksa var olmayan depo isabet sayılırdı (X10)."""
    asil = tara_kaydi([])

    def tara(metin, acik):
        return asil(metin, acik) | ({"bulunamayan": ["o/ozgun"]} if metin == "q1" else {})

    o = sinav_kol.Olcer(tara, {"https": 0, "gh": 0, "model": 0})
    monkeypatch.setattr(kc, "ad_coz", lambda *_: [])
    assert [a["ad"] for a in o.sonuc("cumle-sorgu", CUMLE)["adaylar"]] == ["o/sorgu"]


def test_model_duserse_taban_olculemez_unutulunca_yeniden_sorulur_taze_sayilir(oneri):
    oneri["dus"] = 1
    o = olcer(oneri, [], taze=True)
    dusen = o.sonuc("cumle-sorgu", CUMLE)
    assert dusen["model"] == "model yolu kullanılamadı: codex koşmadı" and not dusen["adaylar"]
    assert o.sonuc("cumle-acik", CUMLE)["model"] == dusen["model"]  # ürün de aynı düşmeyle
    o.unut(CUMLE)
    assert len(o.model_sonuclari()) == 1  # yeniden ölçümde model açık sonucu kaybolmaz
    assert o.sonuc("cumle-sorgu", CUMLE)["adaylar"]
    assert o.model_cevabi == {"taze": 1, "onbellek": 0, "dustu": 1, "aile": {"codex": 1}}
    assert oneri["sorulan"] == [(CUMLE, True), (CUMLE, True)]


def test_urun_ve_tabanlar_tek_oneriyle_taze_ilk_cagriya_sayac_urunu_de_sayar(oneri):
    """`--taze-model` ilk (ve tek) öneri çağrısına uygulanır; ürün kolu modeli yeniden çağırmaz,
    tabanlarla aynı öneriyi alır; taze sayacı ürünle başlayan soruyu da sayar (C6)."""
    cagrilar = []
    o = olcer(oneri, cagrilar, taze=True)
    for kip in ("cumle-acik", "cumle-ad", "cumle-sorgu"):
        o.sonuc(kip, CUMLE)
    assert oneri["sorulan"] == [(CUMLE, True)] and o.model_cevabi["taze"] == 1
    assert (CUMLE, {"queries": ["q1"], "names": ["ad1", "ad2"]}) in cagrilar
    assert (CUMLE, True) not in cagrilar  # ürün kendi öneri çağrısını yapmadı


def test_cagri_sayaci_https_model_cli_ve_surec_sayar_disinda_saymaz():
    """Denetim olayları doğrudan üretilir (süreç başlatılmaz, ağa çıkılmaz)."""

    def surec(*komut):
        sys.audit("subprocess.Popen", komut[0], list(komut), None, None)

    with sinav_kol.cagri_sayaci() as sayac:
        sys.audit("urllib.Request", "https://x.invalid", None, {}, "GET")
        surec("/usr/local/bin/gh", "api")
        surec("codex", "exec")
        surec("sudo", "-n", "-u", "mufettis-codex", "/x")
        surec("/opt/bin/claude", "-p")
        surec("sandbox-exec", "-f", "p.sb", "claude", "-p")  # yalıtımlı web koşusu
        surec("gh", "search", "claude")  # argümanda geçen ad model sayılmaz
    assert sayac == {"https": 1, "surec": 2, "model": 4}
    sys.audit("urllib.Request", "https://x.invalid", None, {}, "GET")
    assert sayac["https"] == 1  # blok dışında sayılmaz
