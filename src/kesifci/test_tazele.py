"""Adayların bugünkü adı ve ölçüsü (`zengin.tazele`; ağsız, sahte GraphQL): taşınan depo tek satır,
bayat ölçü ve arşiv işareti yenilenir, REST'e gidilmez, kapalıyken liste aynen kalır."""

import pytest

from omurga.kesif import kaynaklari as kk
from omurga.kesif import onbellek, toplu
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import zengin as zg
from omurga.kesif.kurallar import temel
from omurga.kesif.test_hiz import dugum, sahte_gh


def _aday(ad, *kaynak, **ek):
    return temel.bos_aday(ad, f"https://github.com/{ad}") | {"kaynak": list(kaynak)} | ek


def test_tasinan_depo_tek_satir_bayat_olcu_yenilenir(tmp_path, monkeypatch):
    monkeypatch.setattr(kk, "github", lambda yol, *a, **k: pytest.fail(f"REST okuması: {yol}"))
    monkeypatch.setitem(toplu.KALICI, "dizin", tmp_path)
    cagri = []
    sahte_gh(monkeypatch, {"facebook/pyrefly": dugum("pyrefly-org/pyrefly"), "o/yok": None,
                           "pyrefly-org/pyrefly": dugum("pyrefly-org/pyrefly")}, cagri)  # fmt: skip
    sonuc = {
        "adaylar": [
            _aday("facebook/pyrefly", "katalog", yildiz=5, katalog_bayat=True),
            _aday("o/yok", "hn", yildiz=7),
            _aday("pyrefly-org/pyrefly", "web", "katalog"),
        ],
        "web": {"adaylar": [{"ad": "facebook/pyrefly"}]},
        "ad_tahmini": {"verilen": [], "bulunan": ["facebook/pyrefly", "o/yok"]},
        "kanal_havuz": ["facebook/pyrefly"],
    }
    with onbellek.kosu():
        zg.tazele(sonuc)
    ilk, yok = sonuc["adaylar"]
    assert len(cagri) == 1 and ilk["ad"] == "pyrefly-org/pyrefly"
    assert ilk["kaynak"] == ["katalog", "web"] and ilk["yildiz"] == 722
    assert "katalog_bayat" not in ilk and yok["ad"] == "o/yok" and yok["yildiz"] == 7
    assert sonuc["web"]["adaylar"][0]["ad"] == "pyrefly-org/pyrefly"
    assert sonuc["ad_tahmini"]["bulunan"] == ["pyrefly-org/pyrefly", "o/yok"]
    assert sonuc["kanal_havuz"] == ["pyrefly-org/pyrefly"]


def test_toplu_okuma_kapaliyken_liste_aynen_kalir(monkeypatch):
    monkeypatch.setattr(kk, "github", lambda yol, *a, **k: pytest.fail(f"REST okuması: {yol}"))
    adaylar = [_aday("o/a", "hn"), _aday("o/b", "hn", yildiz=3)]
    sonuc = {"adaylar": [dict(a) for a in adaylar]}
    with onbellek.kosu():
        zg.tazele(sonuc)
    assert sonuc["adaylar"] == adaylar


def test_tara_tazelemeyi_web_sonrasi_olu_siralamasindan_once_yapar(bos_ag, monkeypatch):
    """Arşivli olduğu canlı okumada belli olan aday geriye alınabilsin."""
    sira = []
    monkeypatch.setattr(ovm.web, "ekle", lambda *_a, **_k: sira.append("web"))
    monkeypatch.setattr(ovm.zg, "tazele", lambda _s: sira.append("tazele"))
    monkeypatch.setattr(ovm, "olu_geriye", lambda adaylar, _b: sira.append("olu") or adaylar)
    ovm.tara("traefik")
    assert sira == ["web", "tazele", "olu"]
