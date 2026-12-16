"""Hız ve GitHub hakkı: depo ölçüsü GraphQL'le toplu (REST biçimine çevrilir, gelmeyen REST'e
kalır), ölçü ve README kalıcı önbellekte (ölçü 7, README 30, "yok" 1 gün; sınavın önbelleği
açıkken devre dışı), hak azken kısık kip, hak bitince tek eksik satırı ve çıkış 3, aşama değiştikçe
tek ilerleme satırı, SIGTERM'de stdout'a "KESİLDİ", Türkçe modelsiz sorguda uyarı."""

import json
import os
import signal
import subprocess
import time

import pytest

from omurga.kesif import hak, komut, onbellek, toplu
from omurga.kesif import kaynaklari as kk
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Taranamadi, ag

HIZ_AC = komut.hiz_ac  # conftest bunu boşa çıkarır; kendi testi asıl işlevi çağırır
GUN = 24 * 3600


def _iki(t: float) -> tuple[float, float]:
    return t, t


def dugum(ad: str, **ek: object) -> dict:
    return {
        "nameWithOwner": ad, "url": f"https://github.com/{ad}", "description": "md link checker",
        "stargazerCount": 722, "pushedAt": "2026-10-22T09:25:26Z", "isArchived": False,
        "owner": {"__typename": "User"}, "licenseInfo": {"spdxId": "ISC"},
        "primaryLanguage": {"name": "JavaScript"},
        "repositoryTopics": {"nodes": [{"topic": {"name": "markdown"}}, {"topic": {"name": "a"}}]},
        "issues": {"totalCount": 16}, "pullRequests": {"totalCount": 3},
    } | ek  # fmt: skip


@pytest.fixture
def kalici(tmp_path, monkeypatch):
    monkeypatch.setitem(toplu.KALICI, "dizin", tmp_path / "depo")
    (tmp_path / "depo").mkdir()
    return tmp_path / "depo"


def sahte_gh(monkeypatch, dugumler: dict[str, dict | None], cagri: list) -> None:
    """GraphQL: sorgudaki takma adlara `dugumler`; None düğümü NOT_FOUND (gh sıfırdan farklı)."""
    monkeypatch.setattr(ag, "kurulu", lambda: True)

    def gh(*arg, **_k):
        sorgu = arg[-1]
        cagri.append(sorgu)
        adlar = [a for a in dugumler if f'"{a.split("/")[1]}"' in sorgu]
        veri = {f"r{i}": dugumler[a] for i, a in enumerate(adlar)}
        cikti = json.dumps({"data": veri})
        if None in veri.values():
            raise subprocess.CalledProcessError(1, ["gh"], output=cikti, stderr="NOT_FOUND")
        return cikti

    monkeypatch.setattr(toplu.gh_baglayici, "gh", gh)


def test_graphql_dugumu_rest_bicimine_aday_ayni():
    rest = toplu.rest_bicimi(dugum("tcort/markdown-link-check"))
    aday = zg.temel.aday_repodan(rest)
    assert aday["yildiz"] == 722 and aday["lisans"] == "ISC" and aday["acik_kayit"] == 19
    assert (
        aday["sahip"] == "kişi"
        and aday["dil"] == "JavaScript"
        and aday["konular"]
        == [
            "a",
            "markdown",
        ]
    )
    assert toplu.rest_bicimi(dugum("o/a", licenseInfo=None))["license"] is None
    arsiv = zg.temel.aday_repodan(toplu.rest_bicimi(dugum("o/a", isArchived=True)))
    assert arsiv["arsiv"] and "arşiv" in arsiv["sahip"]


def test_toplu_okuma_tek_istek_gelmeyen_rest_e_kalir(kalici, monkeypatch):
    cagri, rest = [], []
    sahte_gh(
        monkeypatch, {"o/var": dugum("o/var"), "o/yok": None, "o/eski": dugum("yeni/ad")}, cagri
    )

    def github(yol, parametre=None, ham=False):
        rest.append(yol)
        raise Taranamadi("HTTP Error 404: Not Found", None, ag.Http(404))

    monkeypatch.setattr(kk, "github", github)
    adlar = ("o/var", "o/yok", "o/eski")
    adaylar = {a: {"ad": a, "yildiz": "?"} for a in adlar}
    with onbellek.kosu():
        yok = zg.zenginlestir(adaylar, notlar := {})
    assert len(cagri) == 1 and rest == ["repos/o/yok"]  # yalnız GraphQL'in vermediği REST'e
    assert yok == ["o/yok"] and "repos/o/yok" in notlar  # 404 anlamı aynı: aday çıkar
    assert adaylar["o/var"]["yildiz"] == 722 and adaylar["o/eski"]["ad"] == "yeni/ad"  # taşındı
    cagri.clear()
    with onbellek.kosu():  # ikinci koşu: ölçü ve "yok" diskten, ağ yok
        assert zg.zenginlestir({a: {"ad": a, "yildiz": "?"} for a in adlar}, {}) == ["o/yok"]
    assert not cagri and rest == ["repos/o/yok"]


def test_graphql_dusunce_ya_da_gh_yokken_tek_tek_rest(kalici, monkeypatch):
    okunan = []
    monkeypatch.setattr(ag, "kurulu", lambda: False)
    monkeypatch.setattr(kk, "github", lambda yol, *a, **k: okunan.append(yol) or json.dumps(
        {"full_name": yol[6:], "stargazers_count": 5}))  # fmt: skip
    with onbellek.kosu():
        zg.zenginlestir({"o/a": {"ad": "o/a", "yildiz": "?"}}, {})
    assert okunan == ["repos/o/a"]
    monkeypatch.setattr(ag, "kurulu", lambda: True)
    monkeypatch.setattr(toplu.gh_baglayici, "gh", lambda *a, **k: "bozuk")
    with onbellek.kosu():
        zg.zenginlestir({"o/b": {"ad": "o/b", "yildiz": "?"}}, {})
    assert okunan == ["repos/o/a", "repos/o/b"]


@pytest.mark.parametrize(
    ("yol", "ham", "tazelik"),
    [("repos/o/a", False, 7 * GUN), ("repos/o/a/readme", True, 30 * GUN)],
)
def test_kalici_tazelik_ve_yok_bir_gun(kalici, yol, ham, tazelik):
    sayac = []

    def getir():
        sayac.append(1)
        return "{}"

    assert toplu.kalici(yol, ham, getir) == toplu.kalici(yol, ham, getir) == "{}"
    dosya = next(kalici.glob("*.txt"))
    os.utime(dosya, _iki(time.time() - tazelik + 60))
    toplu.kalici(yol, ham, getir)
    assert len(sayac) == 1
    os.utime(dosya, _iki(time.time() - tazelik - 60))
    toplu.kalici(yol, ham, getir)
    assert len(sayac) == 2

    def yok():
        sayac.append(1)
        raise Taranamadi("404", None, ag.Http(404))

    for _ in range(2):
        with pytest.raises(Taranamadi) as hata:
            toplu.kalici("repos/o/yok", False, yok)
        assert hata.value.http.durum == 404
    assert len(sayac) == 3  # "yok" diskten
    os.utime(next(kalici.glob("*.yok")), _iki(time.time() - GUN - 60))
    with pytest.raises(Taranamadi):
        toplu.kalici("repos/o/yok", False, yok)
    assert len(sayac) == 4


def test_kalici_hata_ve_arama_saklanmaz_sinav_onbellegi_acikken_kapali(
    kalici, tmp_path, monkeypatch
):
    with pytest.raises(Taranamadi):
        toplu.kalici("repos/o/a", False, lambda: (_ for _ in ()).throw(Taranamadi("503")))
    assert not list(kalici.iterdir())
    toplu.kalici("search/repositories", False, lambda: "{}")
    assert not list(kalici.iterdir())
    monkeypatch.setitem(onbellek.DURUM, "dizin", tmp_path / "sinav")
    toplu.kalici("repos/o/a", False, lambda: "{}")
    toplu.onoku(["o/a"])
    assert not list(kalici.iterdir())


def test_kapaliyken_kalici_ve_toplu_yok(monkeypatch):
    monkeypatch.setattr(toplu.gh_baglayici, "gh", lambda *a, **k: pytest.fail("gh çağrıldı"))
    toplu.onoku(["o/a"])
    assert toplu.kalici("repos/o/a", False, lambda: "ag") == "ag"


def test_hiz_ac_hak_okur_kisikken_tek_satir(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setitem(toplu.KALICI, "dizin", None)
    monkeypatch.setattr(hak, "DURUM", {"kalan": None, "sifir": None})
    kalan = {"kalan": 4000}

    def oran(*_a, **_k):
        return json.dumps({"resources": {"core": {"remaining": kalan["kalan"], "reset": 0}}})

    monkeypatch.setattr(hak, "github", oran)
    HIZ_AC()
    assert toplu.KALICI["dizin"] == tmp_path / "lonca-kesifci" / "github-depo"
    assert not hak.kisik() and not capsys.readouterr().err
    kalan["kalan"] = 499
    HIZ_AC()
    assert hak.kisik() and capsys.readouterr().err.count("kısık kip") == 1
    monkeypatch.setattr(hak, "github", lambda *a, **k: "bozuk")
    hak.oku()
    assert not hak.kisik()  # okunamayan hak kısmaz


def test_kisikken_readme_okunmaz_alt_sorgu_zenginlesmez(monkeypatch):
    monkeypatch.setattr(hak, "DURUM", {"kalan": 10.0, "sifir": None})
    monkeypatch.setattr(kk, "gh_oku", lambda *a, **k: pytest.fail("README okundu"))
    zg.readme_oku({"o/a": {"ad": "o/a", "readme": True, "yildiz": 5, "metin": "o/a"}}, [{"x"}], {})


KOTA = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"


def test_hak_bitince_tek_satir_eksik_cikis_3(monkeypatch, capsys):
    def github(yol, parametre=None, ham=False):
        if yol.startswith("search/"):
            ogeler = [{"full_name": "o/iyi", "stargazers_count": 5, "description": "link checker"}]
            return json.dumps({"items": ogeler})
        if yol == "rate_limit":
            return json.dumps({"resources": {"core": {"remaining": 0, "reset": 1797433035}}})
        raise Taranamadi(KOTA, None, ag.Http(403, {}, KOTA))

    monkeypatch.setattr(hak, "DURUM", {"kalan": None, "sifir": None})
    for modul in (ovm, kk, hak):
        monkeypatch.setattr(modul, "github", github)
    hn = {"title": "markdown link checker", "url": "https://github.com/o/hn", "points": 3}
    monkeypatch.setattr(kk, "getir", lambda *a, **k: json.dumps({"hits": [hn]}))
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    with pytest.raises(SystemExit) as cikis:
        ovm.main(["markdown link checker"])
    assert cikis.value.code == 3
    out = capsys.readouterr().out
    saat = time.strftime("%H:%M", time.localtime(1797433035))
    assert out.startswith(f"SONUÇ EKSİK: GitHub hakkı bitti, {saat}'de açılır")
    assert "rate limit" not in out, out  # aday aday "Taranamadı" satırı yok


def test_ikincil_sinir_ya_da_baska_hata_hak_bitti_sayilmaz():
    assert hak.bitti_mi(KOTA) and not hak.bitti_mi("You have exceeded a secondary rate limit")
    sonuc = {"taranamadi": {"repos/o/a": "HTTP 503"}}
    hak.isle(sonuc)
    assert sonuc == {"taranamadi": {"repos/o/a": "HTTP 503"}}


def test_ilerleme_asama_degisince_tek_satir_nabiz_her_sefer(monkeypatch, capsys):
    monkeypatch.setitem(kk.ILERLEME, "bas", time.monotonic())
    monkeypatch.setitem(kk.ILERLEME, "son", None)
    for asama in ("arıyor: a", "arıyor: b", "zenginleştiriyor: 3", "arıyor: c"):
        kk.ilerle(asama)
    kk.ilerle("bekliyor: model", True)
    kk.ilerle("bekliyor: model", True)
    satirlar = capsys.readouterr().err.splitlines()
    assert [s.split("] ")[1] for s in satirlar] == [
        "arıyor: a", "zenginleştiriyor: 3", "arıyor: c", "bekliyor: model", "bekliyor: model",
    ]  # fmt: skip


def test_komut_ilk_satiri_hemen_stdout_temiz(monkeypatch, capsys):
    monkeypatch.setitem(kk.ILERLEME, "bas", None)  # main kurar; test sonunda geri
    monkeypatch.setitem(kk.ILERLEME, "son", None)
    monkeypatch.setattr(ovm, "tara", lambda *a, **k: pytest.fail("bitti"))
    with pytest.raises(pytest.fail.Exception):
        ovm.main(["markdown link checker", "--json"])
    cikti = capsys.readouterr()
    assert "[  0 sn] başladı: markdown link checker" in cikti.err and not cikti.out


def test_sigterm_stdouta_kesildi_sifirdan_farkli(monkeypatch, capsys):
    monkeypatch.setitem(kk.ILERLEME, "bas", None)
    cikis, olduruldu = [], []

    def kesilen(*_a, **_k):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.5)  # işleyici burada koşar
        return pytest.fail("SIGTERM işlenmedi")

    monkeypatch.setattr(ovm, "tara", kesilen)
    monkeypatch.setattr(ovm, "cocuklari_oldur", lambda: olduruldu.append(1))

    def cik(kod):
        cikis.append(kod)
        raise SystemExit(kod)

    monkeypatch.setattr(ovm.os, "_exit", cik)
    onceki = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        ovm.main(["markdown link checker"])
    assert cikis == [143] and olduruldu == [1]
    assert capsys.readouterr().out.startswith("once-var-mi: KESİLDİ, sonuç yok")
    assert signal.getsignal(signal.SIGTERM) == onceki  # işleyici geri kondu


def test_turkce_modelsiz_sorgu_uyarili_eksik(bos_ag):
    sonuc = ovm.tara("sunucu izleme aracı", model=False)
    assert sonuc["eksik"] and sonuc["eksik_nedenleri"][0] == ovm.TURKCE_UYARI
    assert ovm.tablo(sonuc).startswith(f"SONUÇ EKSİK: {ovm.TURKCE_UYARI}")
    assert not ovm.tara("server monitoring tool", model=False)["eksik"]


def test_tarada_olu_aday_geriye(bos_ag, monkeypatch):
    def depo(ad, itme, yildiz=30):
        return {"full_name": ad, "stargazers_count": yildiz, "pushed_at": itme, "description": "x"}

    olu = depo("o/disk-usage", "2019-01-01", 140)  # puanda önde: ilgisi tam, yıldızı çok
    ogeler = [olu, *(depo(f"o/disk-c{i}", "2026-12-01") for i in range(11))]
    for modul in (ovm, kk):
        monkeypatch.setattr(modul, "github", lambda *a, **k: json.dumps({"items": ogeler}))
    adlar = [a["ad"] for a in ovm.tara("disk usage", model=False)["adaylar"]]
    assert adlar[-1] == "o/disk-usage"  # puanda 7. iken ardından gelen canlıların arkasına


def test_readme_toplu_ad_cesitleri_bulunamayan_rest_e(kalici, monkeypatch):
    sorgular, rest = [], []
    monkeypatch.setattr(ag, "kurulu", lambda: True)

    def gh(*arg, **_k):
        sorgular.append(arg[-1])
        veri = {"r0": {"k0": None, "k1": {"text": "# kucuk readme"}}, "r1": {"k0": None}}
        return json.dumps({"data": veri})

    monkeypatch.setattr(toplu.gh_baglayici, "gh", gh)
    monkeypatch.setattr(kk, "github", lambda yol, *a, **k: rest.append(yol) or "# rest")
    with onbellek.kosu():
        toplu.readme_onoku(["o/a", "o/b"])
        assert kk.gh_oku("repos/o/a/readme", ham=True) == "# kucuk readme"
        assert kk.gh_oku("repos/o/b/readme", ham=True) == "# rest"  # docs/README vb.: REST
    assert len(sorgular) == 1 and "HEAD:readme.md" in sorgular[0] and rest == ["repos/o/b/readme"]
    with onbellek.kosu():  # ikinci koşu diskten
        toplu.readme_onoku(["o/a", "o/b"])
    assert len(sorgular) == 1


def test_havuz_adlari_ilk_adaylar_web_ve_kanallar():
    sonuc = {
        "adaylar": [{"ad": f"o/a{i}"} for i in range(40)],
        "web": {"adaylar": [{"ad": "w/x"}]},
        "dizin_komsu": ["d/y"],
        "kanal_havuz": ["k/z"],
    }
    adlar = ovm.havuz_adlari(sonuc)
    assert adlar[: ovm.kh.HAVUZ] == [f"o/a{i}" for i in range(ovm.kh.HAVUZ)]
    assert adlar[ovm.kh.HAVUZ :] == ["w/x", "d/y", "k/z"]


ARAMA_HAKKI = Taranamadi("API rate limit exceeded", None, ag.Http(403, {}, "rate limit"))


@pytest.mark.parametrize(("dusus", "eksik"), [(1, False), (9, True)])
def test_arama_hakki_beklenip_tamamlanirsa_eksik_degil_atlanirsa_eksik(
    bos_ag, monkeypatch, dusus, eksik
):
    sayac: dict[str, int] = {}

    def github(yol, parametre=None, ham=False):
        if yol.startswith("search/"):
            q = repr(sorted((parametre or {}).items()))
            sayac[q] = sayac.get(q, 0) + 1
            if sayac[q] <= dusus:
                raise ARAMA_HAKKI
        return json.dumps({"items": [{"full_name": "o/disk", "stargazers_count": 5}]})

    for modul in (ovm, kk):
        monkeypatch.setattr(modul, "github", github)
    sonuc = ovm.tara("disk usage", model=False)
    assert sonuc["eksik"] is eksik
    atlanan = [a for a in sonuc["arama"]["atlanan"] if a.endswith(" · hak")]
    assert bool(atlanan) is eksik and set(sayac.values()) == {min(dusus, 1) + 1}
