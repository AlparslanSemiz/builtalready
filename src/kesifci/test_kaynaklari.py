"""Keşif kaynak okumaları (ağsız; `getir` sahte): dil süzgeci ve ecosyste.ms 404 ayrımı."""

import json

from omurga.kesif import kaynaklari as kk
from omurga.kesif._dis import Taranamadi, Uygulanamaz
from omurga.kesif.kurallar import temel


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
            raise Taranamadi("HTTP Error 404: Not Found")
        return json.dumps([{"latest_release_published_at": "2026-12-01T00:00:00Z", "downloads": 7}])

    monkeypatch.setattr(kk, "getir", getir)
    taranamadi = {}
    kk.ekosistem([aday], taranamadi)
    assert taranamadi == {} and aday["son_surum"] == "2026-12-01" and "awesome" not in aday

    def kopuk(url):
        raise Taranamadi("HTTP Error 503: Service Unavailable")

    monkeypatch.setattr(kk, "getir", kopuk)
    kk.ekosistem([temel.aday_repodan(r)], taranamadi)
    assert "ecosyste.ms/o/a" in taranamadi  # aday başına not; ölçümde kaynak düşmüş sayılmaz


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
