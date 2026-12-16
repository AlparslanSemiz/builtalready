"""README'si kısa aracın ek kanıtı: liste açıklaması, ana sayfa, robots.txt, adres süzgeci."""

from datetime import UTC, date, datetime

import pytest

from kesifci import ek_kanit, hakem, toplu
from kesifci import kaynak_dizini as kd
from kesifci import zengin as zg
from kesifci._dis import Taranamadi, ag
from kesifci.kurallar import hakem as kh
from kesifci.kurallar import hukum, kanit, temel
from kesifci.test_hakem import sonuc
from kesifci.test_hiz import dugum

SAYFA = """<html><head><title>Wiki</title><style>.x{}</style>
<meta name="description" content="A simple wiki engine."></head><body><nav>Pricing</nav>
<p>All data is stored in <b>plain</b> text files.</p><p>No database is required.</p>
<script>var docker = 1</script></body></html>"""


def _aday(**ek):
    return {"ad": "o/wiki", "aciklama": "wiki", "readme_hakem": "See the site.",
            "ana_sayfa": "http://wiki.example/", **ek}  # fmt: skip


@pytest.fixture(name="ag_sahte")
def _ag_sahte(monkeypatch):
    sayfalar: dict[str, str | Taranamadi] = {"https://wiki.example/": SAYFA}

    def oku(adres):
        if adres not in sayfalar:
            raise Taranamadi("yok", None, ag.Http(404))
        if isinstance(cevap := sayfalar[adres], Taranamadi):
            raise cevap
        return cevap

    monkeypatch.setattr(ek_kanit.kk, "https_oku", oku)
    monkeypatch.setattr(kd, "acik", lambda: False)
    return sayfalar


def test_ana_sayfa_duz_metin_blok_siniri_korunur_betik_ve_menu_atilir(ag_sahte):
    a = _aday()
    assert ek_kanit.ekle([a], sayfa=True) == 1
    metin = a["ek_kanit"]
    assert "All data is stored in plain text files.. No database is required." in metin
    assert metin.startswith("Wiki. A simple wiki engine.")
    assert "docker" not in metin and "Pricing" not in metin and ag_sahte


def test_ek_kanit_sarti_kanitlar_alinti_iki_kaynaga_yayilamaz(ag_sahte):
    a = _aday()
    ek_kanit.ekle([a], sayfa=True)
    kosul = [{"tur": "is", "metin": "wiki engine", "kaynak": "girdi"},
             {"tur": "must_not", "metin": "requires a database", "kaynak": "girdi"}]  # fmt: skip
    d = [{"c": 1, "s": "met", "q": "A simple wiki engine"},
         {"c": 2, "s": "met", "q": "No database is required"}]  # fmt: skip
    assert kh.dogrulanan(a, kosul, d) == {1: "met", 2: "met"}
    assert kh.dogrulanan(_aday(), kosul, d) == {1: "unknown", 2: "unknown"} and ag_sahte
    v = kh.aday_verisi(a)
    metin = kanit.metin(v["readme"], v["homepage_and_lists"])
    assert kanit.gecerli("A simple wiki engine", metin)
    assert not kanit.gecerli("See the site Wiki A simple wiki", metin)
    sinir = kanit.metin("backup tool", "without config")  # olumsuzluk da parçayı aşmaz
    assert not kanit.gecerli("backup tool without", sinir)


def test_hizli_kosuda_uzun_readmede_ve_izinsizde_sayfa_okunmaz(ag_sahte):
    hizli, uzun, izinsiz = _aday(), _aday(readme_hakem="x" * ek_kanit.KISA), _aday()
    ek_kanit.ekle([hizli], sayfa=False)
    ek_kanit.ekle([uzun], sayfa=True)
    assert hizli["ek_kanit"] == "" and "ek_kanit" not in uzun
    assert "homepage_and_lists" not in kh.aday_verisi(hizli)  # istem ek kanıtsızda değişmez
    ag_sahte["https://wiki.example/robots.txt"] = "User-agent: *\nDisallow: /"
    ek_kanit.ekle([izinsiz], sayfa=True)
    assert izinsiz["ek_kanit"] == ""
    ag_sahte["https://wiki.example/robots.txt"] = Taranamadi("500", None, ag.Http(500))
    ek_kanit.ekle([izinsiz], sayfa=True)
    assert izinsiz["ek_kanit"] == ""  # robots okunamadı: izin varsayılmaz


@pytest.mark.parametrize("ham", [
    "https://127.0.0.1/", "https://[::1]/", "https://localhost/", "https://a.example:8443/",
    "https://u:p@a.example/", "https://github.com/o/wiki", "ftp://a.example/", "?", None,
])  # fmt: skip
def test_ic_ag_kapi_kullanici_ve_github_adresi_okunmaz(ham):
    assert ek_kanit.adres(ham) is None


def test_liste_aciklamalari_tekrarsiz_kucuk_harf_dosya_yoksa_bos(dizin, monkeypatch):
    assert kd.aciklamalar(["Restic/Restic", "o/yok"], dizin) == {"restic/restic": "fast backup"}
    monkeypatch.setattr(kd, "LISTE_HARF", 4)
    assert kd.aciklamalar(["restic/restic"], dizin) == {"restic/restic": "fast\nback"}
    monkeypatch.setattr(kd, "dizin_yolu", lambda: dizin)
    a = {"ad": "restic/restic", "readme_hakem": "kisa"}
    assert ek_kanit.ekle([a], sayfa=False) == 1 and a["ek_kanit"] == "fast\nback"


def test_risk_yeni_ve_lisanssiz_depoyu_soyler_eskiyi_ve_bilinmeyeni_soylemez():
    bugun = date(2026, 12, 16)
    yeni = {"ad": "o/x", "lisans": "yok", "yildiz": 50, "dogum": "2026-12-14"}
    assert hukum.riskler(yeni, bugun) == ["lisans algılanmadı", "2 günlük depo"]
    assert hukum.riskler({"ad": "o/x", "dogum": "2026-11-16"}, bugun) == []  # 30 gün: yeni değil
    assert hukum.riskler({"ad": "o/x"}, bugun) == []


def test_ana_sayfa_adresi_githubdan_hakemin_istemine_ve_riske_ulasir(
    ag_sahte, modelli, monkeypatch
):
    """Uçtan uca: GraphQL düğümü → canlı satır → `tazele` → README okuma → istem ve risk notu."""
    bugun = datetime.now(UTC).date().isoformat()
    r = dugum("o/wiki", homepageUrl="http://wiki.example", createdAt=bugun, licenseInfo=None)
    canli = temel.aday_repodan(toplu.rest_bicimi(r))
    monkeypatch.setattr(zg, "_canli", lambda ad: canli if ad == "o/wiki" else None)
    monkeypatch.setattr(zg.toplu, "onoku", lambda adlar: None)
    monkeypatch.setattr(hakem.kk, "gh_oku", lambda *a, **k: "See the site.")
    s = sonuc() | {"ad_tahmini": {}}
    s["adaylar"] = [{"ad": "o/wiki", "aciklama": "wiki", "kaynak": ["katalog"]}]
    zg.tazele(s)
    istemler = []

    def sor(istem):
        istemler.append(istem)
        return {"items": [{"id": 1, "checks": [], "why": "-"}]}

    hakem.degerlendir(s, sor, derin=True)
    assert "No database is required." in istemler[0] and ag_sahte
    risk = s["hakem"]["ayrinti"]["risk"]
    assert "lisans algılanmadı" in risk and risk[-1] == "0 günlük depo"
