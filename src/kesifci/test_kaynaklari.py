"""Keşif kaynak okumaları (ağsız; `getir` sahte): dil süzgeci ve ecosyste.ms 404 ayrımı."""

import functools
import json
import time

import pytest

from omurga.kesif import kaynaklari as kk
from omurga.kesif import onbellek
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Taranamadi, Uygulanamaz, ag
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar import temel

SORGU = "markdown link checker"


def test_paket_ara_baska_dilde_kayda_gitmez(monkeypatch):
    cagri = []
    monkeypatch.setattr(
        kk, "getir", lambda url: cagri.append(url) or '{"objects": [], "crates": []}'
    )
    assert kk.paket_ara("task runner python", "npm") == []
    assert kk.paket_ara("task runner python", "crates") == []
    assert cagri == []  # python sorgusunda npm ve crates.io'ya çağrı yok
    kk.paket_ara("task runner rust", "crates")
    assert len(cagri) == 1 and cagri[0].startswith("https://crates.io/")


def test_ekosistem_404_yok_demektir_baska_hata_taranamadi(monkeypatch):
    r = {"full_name": "o/a", "stargazers_count": 3, "language": "Python"}
    aday = temel.aday_repodan(r)

    def getir(url):
        if "awesome" in url:
            raise Taranamadi("HTTP Error 404: Not Found", None, ag.Http(404))
        return json.dumps([{"latest_release_published_at": "2026-12-01T00:00:00Z", "downloads": 7}])

    monkeypatch.setattr(kk, "getir", getir)
    taranamadi = {}
    zg.ekosistem([aday], taranamadi)
    assert taranamadi == {} and aday["son_surum"] == "2026-12-01" and "awesome" not in aday

    def kopuk(url):
        raise Taranamadi("HTTP Error 503: 404 upstream", None, ag.Http(503))

    monkeypatch.setattr(kk, "getir", kopuk)
    zg.ekosistem([temel.aday_repodan(r)], taranamadi)
    assert "ecosyste.ms/o/a" in taranamadi  # aday başına not; ölçümde kaynak düşmüş sayılmaz
    with pytest.raises(Taranamadi):  # deps.dev de: iletideki "404" kayıt yok demek değil
        zg.scorecard("o/a")
    monkeypatch.setattr(kk, "getir", lambda url: getir("awesome"))
    assert zg.scorecard("o/a") == "yok"


def test_github_ara_reddedilen_varyanti_atlar_eksik_saymaz(monkeypatch):
    """GitHub'ın reddettiği varyant (422) atlanır: öteki varyantların adayları gelir, hata yok."""
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append((parametre or {})["q"])
        if len(cagri) == 1:
            raise Uygulanamaz("gh api search/repositories: HTTP 422")
        return json.dumps({"items": [{"full_name": "o/r", "description": "x"}]})

    monkeypatch.setattr(kk, "github", github)
    adaylar, hatalar = kk.github_ara("terminal multiplexer")
    assert len(cagri) > 1 and hatalar == [] and [a["ad"] for a in adaylar] == ["o/r"]


def test_kosu_icinde_ayni_istek_bir_kez_hata_bellege_girmez(monkeypatch):
    """Koşu belleği: aynı GitHub isteği (eşzamanlı da olsa) bir kez gider; hata saklanmaz;
    bellek kapalıyken her çağrı ağa gider."""
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append(yol)
        if cagri == ["repos/a/b", "repos/k/k"]:  # ilk deneme kopar
            raise Taranamadi("HTTP 502")
        return yol

    monkeypatch.setattr(kk, "github", github)
    with onbellek.kosu():
        sonuclar = kk.eszamanli([lambda: kk.gh_oku("repos/a/b") for _ in range(6)])
        assert [s.result() for s in sonuclar] == ["repos/a/b"] * 6 and cagri == ["repos/a/b"]
        with pytest.raises(Taranamadi):
            kk.gh_oku("repos/k/k")
        assert kk.gh_oku("repos/k/k") == "repos/k/k" and cagri.count("repos/k/k") == 2
    kk.gh_oku("repos/a/b")
    assert cagri.count("repos/a/b") == 2  # koşu bitti: bellek kapalı


def test_eszamanli_sirayi_korur_hata_yerinde_doner():
    def bekle_ve_don(n):
        time.sleep(0.01 * (3 - n))  # sonuncu önce biter
        if n == 1:
            raise Uygulanamaz("x")
        return n

    sonuclar = kk.eszamanli([functools.partial(bekle_ve_don, n) for n in range(3)])
    assert sonuclar[0].result() == 0 and sonuclar[2].result() == 2
    assert isinstance(sonuclar[1].exception(), Uygulanamaz)


@pytest.mark.parametrize(
    ("sayfa", "not_"),
    [
        ({"items": [{"full_name": "o/r"}], "incomplete_results": True}, "incomplete_results"),
        ({"items": [{"full_name": "o/r"}, None]}, "1 öğe biçim dışı"),
    ],
)
def test_eksik_ya_da_kismen_bozuk_sayfa_adayi_korur_varyanti_eksik_isaretler(
    monkeypatch, sayfa, not_
):
    """GitHub'ın açık eksiklik bildirimi ve tek bozuk öğe: aday kalır, her varyant not alır
    (C11, C12; eskiden ikisi de sessizdi, sonuç tam sayılıyordu)."""
    monkeypatch.setattr(kk, "gh_oku", lambda *_a, **_k: json.dumps(sayfa))
    adaylar, hatalar = kk.github_ara("markdown link checker")
    assert [a["ad"] for a in adaylar] == ["o/r"]
    assert hatalar and all(not_ in h for h in hatalar)


def test_kota_yuzunden_dusen_varyant_eksik_nedenidir(monkeypatch):
    """Yeniden denemede de kota veren tek varyant: öteki varyantların adayları kalır, varyant
    `github-arama (1 varyant)` notu alır ve sonuç eksiktir."""

    def gh_oku(_yol, parametre=None, **_k):
        if "in:name" in str((parametre or {}).get("q")):
            raise Taranamadi("HTTP Error 403: You have exceeded a secondary rate limit")
        return json.dumps({"items": [{"full_name": "o/r"}]})

    monkeypatch.setattr(kk, "gh_oku", gh_oku)
    taranamadi: dict[str, str] = {}
    adaylar = ovm.kaynak_tara({"ad": "github-arama", "tarama": "github-arama"}, SORGU, taranamadi)
    assert [a["ad"] for a in adaylar] == ["o/r"] and list(taranamadi) == [
        "github-arama (1 varyant)"
    ]
    sonuc = {"taranamadi": taranamadi, "adaylar": adaylar, "model": ""}
    assert kt.eksik_nedenleri(sonuc) == ["github-arama (1 varyant) taranamadı"]


def test_zenginlestirmede_404_donen_depo_hangi_kaynaktan_olsa_cikar(monkeypatch):
    """HN, paket ya da liste adayı: HTTP durumu 404 dönen depo adaylardan çıkar, not kalır; başka
    hata (502, zaman aşımı) adayı düşürmez, iletide ya da adda "404" geçse de (Codex-eski 5, X7)."""
    hatalar = {
        "repos/o/olu": Taranamadi("gh: Not Found", None, ag.Http(404)),
        "repos/o/kopuk": Taranamadi("HTTP Error 502: Bad Gateway", None, ag.Http(502)),
        "repos/o/http404": Taranamadi("zaman aşımı (20 sn) (gh api repos/o/http404)"),
        "repos/o/c404": Taranamadi("HTTP Error 502: 404 upstream", None, ag.Http(502)),
    }

    def gh_oku(yol, *_a, **_k):
        if yol in hatalar:
            raise hatalar[yol]
        return json.dumps({"full_name": "o/var", "stargazers_count": 7})

    monkeypatch.setattr(kk, "gh_oku", gh_oku)
    adaylar = {ad: temel.bos_aday(ad, "") for ad in ("o/olu", "o/kopuk", "o/http404", "o/c404")}
    adaylar["o/var"] = temel.bos_aday("o/var", "")
    taranamadi: dict[str, str] = {}
    assert zg.zenginlestir(adaylar, taranamadi) == ["o/olu"]
    assert sorted(adaylar) == ["o/c404", "o/http404", "o/kopuk", "o/var"]
    assert adaylar["o/var"]["yildiz"] == 7 and "repos/o/olu" in taranamadi
