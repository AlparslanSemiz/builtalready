"""Yenilik beslemeleri (ağsız, küçük sabit besleme metinleriyle)."""

import json
from datetime import UTC, datetime

import pytest

from omurga.kesif import katalog_kur as kur
from omurga.kesif import yenilik_kaynak as yk
from omurga.kesif._dis import Taranamadi, Uygulanamaz

SIMDI = datetime(2026, 12, 16, 21, tzinfo=UTC)


def _rss(*maddeler: str) -> str:
    return f'<?xml version="1.0"?><rss><channel><title>t</title>{"".join(maddeler)}</channel></rss>'


def _madde(
    baslik: str, link: str, tarih: str = "Fri, 11 Dec 2026 08:00:00 GMT", ek: str = ""
) -> str:
    return f"<item><title>{baslik}</title><link>{link}</link><pubDate>{tarih}</pubDate>{ek}</item>"


def _sahte(monkeypatch, cevaplar: dict[str, str]) -> list[str]:
    istenen = []

    def getir(adres: str, azami: int = 0) -> str:
        istenen.append(adres)
        for parca, cevap in cevaplar.items():
            if parca in adres:
                return cevap
        raise Taranamadi("HTTP 404")

    monkeypatch.setattr(yk, "getir", getir)
    return istenen


@pytest.mark.parametrize("bas", ["<!DOCTYPE rss [", '<!ENTITY x "y">', "<! doctype x>"])
def test_dtd_ya_da_varlik_tasiyan_besleme_reddedilir(bas):
    with pytest.raises(Taranamadi, match="DTD"):
        yk.maddeler(bas + _rss(_madde("a", "b")))


def test_madde_sayisi_sinirli_ve_cdata_atom_baglantisi_okunur():
    assert len(yk.maddeler(_rss(*[_madde("a", "b")] * (yk.MADDE_AZAMI + 5)))) == yk.MADDE_AZAMI
    atom = '<title><![CDATA[ A &amp; B ]]></title><link href="https://x.example/a?b=1&amp;c=2"/>'
    parca = yk.maddeler(f"<feed><entry>{atom}</entry></feed>")[0]
    assert (yk.alan(parca, "title").strip(), yk.baglanti(parca)) == (
        "A & B",
        "https://x.example/a?b=1&c=2",
    )


def test_depo_adresi_yalniz_kok_ve_gercek_sahip():
    metin = (
        '<a href="https://github.com/a/b">x</a> https://github.com/c/d.git. '
        "https://github.com/e/f/pull/3 https://github.com/sponsors/g "
        "https://github.com/h/i/ &quot;https://github.com/j/k&quot; https://github.com/a/b"
    )
    assert yk.depolar_metinden(metin) == ["a/b", "c/d", "h/i", "j/k"]


def test_trend_dusen_dil_notta_hepsi_duserse_taranamadi(monkeypatch):
    madde = _madde("o/r", "https://github.com/o/r")
    istenen = _sahte(monkeypatch, {"weekly/all": _rss(madde, madde), "weekly/go": _rss(madde)})
    o = yk.trend(7, SIMDI)
    assert (o.girdi, o.depolar) == (3, ["o/r"])
    assert "python: HTTP 404" in o.not_ and "/weekly/" in istenen[0]
    _sahte(monkeypatch, {})
    with pytest.raises(Taranamadi):
        yk.trend(1, SIMDI)


def test_hn_github_deposu_ve_guvenli_gitlab_adresi(monkeypatch):
    hits = [
        {"url": "https://github.com/o/r/tree/main", "title": "Show HN: R"},
        {"url": "https://gitlab.com/g/p/-/tree/main", "title": "Show HN: P – araç"},
        {"url": "https://site.example/", "title": "Show HN: site"},
        "bozuk",
    ]
    istenen = _sahte(monkeypatch, {"algolia": json.dumps({"hits": hits})})
    o = yk.hn(7, SIMDI)
    assert (o.girdi, o.depolar) == (4, ["o/r"])
    assert o.disarida == [
        {"ad": "gitlab.com/g/p", "link": "https://gitlab.com/g/p", "aciklama": "P – araç"}
    ]
    assert "points%3E%3D20" in istenen[0] and "show_hn" in istenen[0]


def test_console_sponsor_ve_eski_disarida_guvensiz_baglanti_bos(monkeypatch):
    aciklama = "&lt;p&gt;Kısa &lt;b&gt;tanım&lt;/b&gt;.&lt;/p&gt;&lt;p&gt;x&lt;/p&gt;"
    aciklama = f"<description>{aciklama}</description>"
    besleme = _rss(
        _madde("Sponsor: S", "https://console.dev/out/s"),
        _madde("Eski", "https://console.dev/out/e", "Mon, 01 Dec 2026 08:00:00 GMT"),
        _madde("Arac", "https://console.dev/out/a", ek=aciklama),
        _madde("Kotu", "javascript:alert(1)"),
    )
    _sahte(monkeypatch, {"console.dev": besleme})
    o = yk.console(7, SIMDI)
    assert [(d["ad"], d["link"]) for d in o.disarida] == [
        ("Arac", "https://console.dev/out/a"),
        ("Kotu", ""),
    ]
    assert o.disarida[0]["aciklama"] == "Kısa tanım."


def test_selfhst_penceredeki_sayi_sayfasindan_depo(monkeypatch):
    besleme = _rss(
        _madde("Yazı", "https://selfh.st/post/x/"),
        _madde("Sayı", "https://selfh.st/weekly/2026-12-11/"),
        _madde("Eski", "https://selfh.st/weekly/2026-11-01/", "Sun, 01 Nov 2026 08:00:00 GMT"),
    )
    sayfa = '<a href="https://github.com/s/h">'
    istenen = _sahte(monkeypatch, {"selfh.st/rss": besleme, "weekly/2026-12-11": sayfa})
    assert yk.selfhst(7, SIMDI)[:2] == (1, ["s/h"])
    assert not any("2026-11-01" in a for a in istenen)


def test_twir_sablon_baglanti_sayilmaz_gun_duzeyinde_pencere(monkeypatch):
    def sayi(tarih: str, *depolar: str) -> str:
        govde = "".join(f'&lt;a href="https://github.com/{d}"&gt;' for d in depolar)
        return f"<entry><published>{tarih}</published><content>{govde}</content></entry>"

    sablon = "rust-lang/twir"
    sayilar = [
        sayi("2026-12-09T00:00:00-05:00", sablon, "y/eni"),
        sayi("2026-12-02T00:00:00-05:00", sablon, "e/ski"),
        sayi("2026-11-25T00:00:00-05:00", sablon),
    ]
    besleme = f"<feed>{''.join(sayilar)}</feed>"
    _sahte(monkeypatch, {"this-week": besleme})
    assert yk.twir(7, SIMDI)[:2] == (1, ["y/eni"])


def test_taze_katalog_son_haftanin_arsivsiz_depolari(monkeypatch, tmp_path):
    yol = tmp_path / "taze.db"
    satirlar = [
        (1, "a/yeni", "x", "", 50, "mit", "Go", "2026-11-15", 0),
        (2, "b/arsiv", "x", "", 90, "mit", "Go", "2026-11-18", 1),
        (3, "c/eski", "x", "", 99, "mit", "Go", "2026-10-01", 0),
    ]
    kur.yaz(yol, satirlar, {}, {"son_goruntu": "2026-11-19 09:00:00"})
    monkeypatch.setenv("LONCA_TAZE", str(yol))
    o = yk.taze(7, SIMDI)
    assert (o.depolar, o.not_) == (["a/yeni"], "son görüntü 2026-11-19 (bayat)")
    monkeypatch.setenv("LONCA_TAZE", str(tmp_path / "yok.db"))
    with pytest.raises(Uygulanamaz):
        yk.taze(7, SIMDI)
