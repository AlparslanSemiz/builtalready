"""Keşifçi zenginleştirme ve kayıt eşleştirmesi (9. tur; ağ sahtedir): ecosyste.ms ve deps.dev
ilk hatalarda durmaz, "Kayıtta" başlığı yalnız gösterilen adayları sayar ve yaygın sözcükle
eşleşmez, lisans notu "algılanmadı" der."""

import datetime
import json

from omurga.kesif import kayit
from omurga.kesif import kaynaklari as kk
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Taranamadi
from omurga.kesif.kurallar import temel


def _depo(ad, **ek):
    return {"full_name": ad, "stargazers_count": 50, "description": "markdown link checker"} | ek


def _repolar(n):
    return [temel.aday_repodan(_depo(f"o/r{i}", language="Python")) for i in range(n)]


def test_ekosistem_ilk_hatalarda_durmaz_sonraki_adayin_verisi_gelir(monkeypatch):
    def getir(url, *_a, **_k):
        if any(f"o%2Fr{i}" in url for i in range(3)):
            raise Taranamadi("HTTP Error 503")
        if "awesome" in url:
            return json.dumps({"categories": ["a", "b"]})
        return json.dumps([{"latest_release_published_at": "2026-12-01", "downloads": 7}])

    monkeypatch.setattr(kk, "getir", getir)
    adaylar, taranamadi = _repolar(4), {}
    zg.ekosistem(adaylar, taranamadi)
    assert len(taranamadi) == 3 and adaylar[3]["awesome"] == 2 and adaylar[3]["indirme_ay"] == 7


def test_puanla_hata_aday_basina_en_az_bir_puanla_bakildi(monkeypatch):
    def getir(url, *_a, **_k):
        if "o%2Fr0" in url:
            raise Taranamadi("HTTP Error 503")
        return json.dumps({"scorecard": {"overallScore": 7.5}})

    monkeypatch.setattr(kk, "getir", getir)
    adaylar, bakilan, taranamadi = _repolar(2), [], {}
    zg.puanla(adaylar, bakilan, taranamadi)
    assert adaylar[1]["scorecard"] == "7.5" and bakilan == ["deps.dev"]
    assert list(taranamadi) == ["deps.dev/o/r0"]  # not ("/"): kaynak düşmüş sayılmaz
    monkeypatch.setattr(kk, "getir", lambda *_a, **_k: (_ for _ in ()).throw(Taranamadi("503")))
    bakilan, taranamadi = [], {}
    zg.puanla(_repolar(2), bakilan, taranamadi)
    assert bakilan == [] and taranamadi == {"deps.dev": "503"}


def _kayit(ad, ne_icin):
    return {
        "ad": ad,
        "url": f"https://github.com/o/{ad}",
        "durum": "kullaniliyor",
        "ne_icin": ne_icin,
    }


def test_kayitta_basligi_yalniz_gosterilen_adaylari_sayar():
    veri = {"kaynak": [_kayit("on", "x"), _kayit("yirmi", "y")], "elenen": []}
    adaylar = [temel.bos_aday(f"o/a{i}", f"https://github.com/o/a{i}") for i in range(25)]
    adaylar[3] = temel.bos_aday("o/on", "https://github.com/o/on")
    adaylar[20] = temel.bos_aday("o/yirmi", "https://github.com/o/yirmi")
    sonuc = {"adaylar": adaylar, "kayitta": [], "bakilan_kaynaklar": [], "taranamadi": {}}
    kayit.isaretle(veri, sonuc)
    assert [ad for _, ad, _, _ in sonuc["kayitta"]] == ["on"]  # 21. aday tabloda yok
    assert adaylar[20]["bizde"] == "kayıtta: kullaniliyor"  # işaret yine konur (--hepsi, JSON)


def test_kayitta_ara_yaygin_sozcukle_eslesmez():
    veri = {
        "kaynak": [
            _kayit("runner", "Tool that runs a command when files change"),
            _kayit("lychee", "Markdown link checker"),
        ]
    }
    yaygin = "I need a tool that watches files and re-runs a command"
    assert kayit.kayitta_ara(veri, yaygin) == []
    assert [ad for _, ad, _, _ in kayit.kayitta_ara(veri, "markdown link checker")] == ["lychee"]


def test_lisans_notu_algilanmadi_der():
    aday = temel.aday_repodan(_depo("o/r"))
    assert aday["lisans"] == "yok"
    notlar = kayit.kalite_notlari(aday, datetime.date(2026, 12, 15))
    assert "lisans algılanmadı" in notlar and "lisans yok" not in notlar


def test_tasinma_denetimi_yalniz_gosterilen_katalog_adaylarinda(monkeypatch):
    """Taşınma okuması (GitHub isteği) yalnız tabloda gösterilen ilk adaylardaki katalog adayına
    gider (M29: 16. sıradaki katalog adayı okunmaz)."""
    okunan = []
    monkeypatch.setattr(zg, "tasinanlar", lambda adaylar: okunan.extend(adaylar) or [])
    adaylar = [temel.bos_aday(f"o/a{i}", f"https://github.com/o/a{i}") for i in range(20)]
    for i in (2, 16):
        adaylar[i]["katalog_bayat"] = True
    sonuc = {"adaylar": adaylar, "kayitta": [], "bakilan_kaynaklar": [], "taranamadi": {}}
    kayit.isaretle({"kaynak": [], "elenen": []}, sonuc)
    assert [a["ad"] for a in okunan] == ["o/a2"]
