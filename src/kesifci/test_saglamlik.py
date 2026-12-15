"""Keşifçi sağlamlık sınamaları (çalışma zamanı kırıcısı, 15.12 9. tur; ağ sahtedir): tek kaynağın
ya da tek öğenin hatası koşuyu düşürmez, eksik sonuç açıkça söylenir, süreçler ve kota."""

import json
import socket
import time

import pytest

from omurga.kesif import kaynaklari as kk
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Taranamadi, ag
from omurga.kesif.kurallar import temel

SORGU = "markdown link checker"


@pytest.fixture(autouse=True)
def _agsiz(monkeypatch, tmp_path):
    def yasak(*_a, **_k):
        raise AssertionError("gerçek ağ")

    monkeypatch.setattr(socket.socket, "connect", yasak)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "yok.db"))
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))


def _depo(ad, **ek):
    return {"full_name": ad, "stargazers_count": 50, "description": "markdown link checker"} | ek


def sahte_ag(monkeypatch, getir=None, ogeler=None):
    """GitHub araması `ogeler` döndürür, öteki GitHub okuması 404; HTTPS `getir` (yoksa 404)."""

    def github(yol, parametre=None, ham=False):
        if yol.startswith("search/"):
            return json.dumps({"items": ogeler if ogeler is not None else [_depo("o/iyi")]})
        raise Taranamadi("HTTP Error 404: Not Found")

    def yok(url, *_a, **_k):
        raise Taranamadi("HTTP Error 404: Not Found")

    for modul in (ovm, kk):
        monkeypatch.setattr(modul, "github", github)
    monkeypatch.setattr(kk, "getir", getir or yok)


def test_derin_json_tek_kaynagi_dusurur_kosuyu_degil(monkeypatch):
    with pytest.raises(Taranamadi, match="JSON"):
        ag.json_oku("[" * 100_000)

    def getir(url, *_a, **_k):
        if url.startswith("https://hn.algolia.com/"):
            return "[" * 100_000
        raise Taranamadi("HTTP Error 404: Not Found")

    sahte_ag(monkeypatch, getir)
    sonuc = ovm.tara(SORGU, model=False)
    assert "JSON" in sonuc["taranamadi"]["hn"] and "github-arama" in sonuc["bakilan_kaynaklar"]
    assert [a["ad"] for a in sonuc["adaylar"]] == ["o/iyi"]


def test_kaynagin_beklenmeyen_hatasi_ic_hata_notu_olur(monkeypatch):
    sahte_ag(monkeypatch)

    def bozuk(_sorgu):
        return 1 // 0

    monkeypatch.setattr(kk, "hn_ara", bozuk)
    sonuc = ovm.tara(SORGU, model=False)
    assert sonuc["taranamadi"]["hn"] == "iç hata: ZeroDivisionError"
    assert [a["ad"] for a in sonuc["adaylar"]] == ["o/iyi"]


def test_zenginlestirmenin_beklenmeyen_hatasi_aday_basina_not(monkeypatch):
    def gh_oku(yol, *_a, **_k):
        if yol == "repos/o/a":
            raise IndexError("x")
        return json.dumps(_depo(yol.removeprefix("repos/")))

    monkeypatch.setattr(kk, "gh_oku", gh_oku)
    adaylar = {ad: temel.bos_aday(ad, f"https://github.com/{ad}") for ad in ("o/a", "o/b")}
    taranamadi: dict[str, str] = {}
    zg.zenginlestir(adaylar, taranamadi)
    assert taranamadi == {"repos/o/a": "iç hata: IndexError"} and adaylar["o/b"]["yildiz"] == 50


def test_bozuk_tek_oge_yalniz_kendini_dusurur(monkeypatch):
    ogeler = [
        _depo("o/bir"),
        _depo("o/tuhaf", pushed_at=12345, stargazers_count="çok", topics="x", description=5),
        {"full_name": "../../x"},
        "metin",
        _depo("o/iki"),
    ]
    sahte_ag(monkeypatch, ogeler=ogeler)
    adaylar, hatalar = kk.github_ara(SORGU)
    ad = {a["ad"]: a for a in adaylar}
    assert set(ad) == {"o/bir", "o/tuhaf", "o/iki"} and hatalar == []
    tuhaf = ad["o/tuhaf"]
    assert (tuhaf["yildiz"], tuhaf["son_itme"], tuhaf["konular"], tuhaf["aciklama"]) == (
        "?",
        "?",
        [],
        "?",
    )
    assert ad["o/iki"]["rrf"] > 0  # sonraki öğe düşmedi


def test_hepsi_bozuk_sayfa_varyanti_taranamadi_yapar(monkeypatch):
    sahte_ag(monkeypatch, ogeler=[{}, {"full_name": 3}])
    with pytest.raises(Taranamadi, match="biçim dışı"):
        kk.github_ara(SORGU)


def test_bayt_damlatan_sunucu_istek_suresinde_kesilir(monkeypatch):
    """Soket zaman aşımı tek okumaya bakar; her 50 ms'de bir bayt gelen gövde toplam süreyle
    kesilir (çalışma zamanı B2: 90 sn damlatma koşuyu 150 sn tutuyordu)."""

    class Damla:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, _n):
            time.sleep(0.05)
            return b"x"

    monkeypatch.setattr(ag, "ISTEK_SURESI", 0.3)
    monkeypatch.setattr(ag.urllib.request, "urlopen", lambda *_a, **_k: Damla())
    bas = time.monotonic()
    with pytest.raises(Taranamadi, match="süre doldu"):
        ag.getir("https://hn.algolia.com/api/v1/search", azami=1024)
    assert time.monotonic() - bas < 2.5
