"""Keşifçi sağlamlık sınamaları (çalışma zamanı kırıcısı, 15.12 9. tur; ağ sahtedir): tek kaynağın
ya da tek öğenin hatası koşuyu düşürmez, eksik sonuç açıkça söylenir, süreçler ve kota."""

import email.message
import json
import os
import socket
import subprocess
import threading
import time
import urllib.error

import pytest

from omurga.kesif import kaynaklari as kk
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Taranamadi, ag, calistir, cocuklari_oldur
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


def _hn_getir(url, *_a, **_k):
    if url.startswith("https://hn.algolia.com/"):
        hit = {"title": "markdown link checker", "url": "https://github.com/o/hn", "points": 3}
        return json.dumps({"hits": [hit]})
    raise Taranamadi("HTTP Error 404: Not Found")


def test_github_dusunce_sonuc_eksik_ustte_json_ve_cikis_3(monkeypatch, capsys):
    sahte_ag(monkeypatch, _hn_getir)

    def kopuk(yol, parametre=None, ham=False):
        raise Taranamadi("HTTP Error 503: Service Unavailable")

    for modul in (ovm, kk):
        monkeypatch.setattr(modul, "github", kopuk)
    with pytest.raises(SystemExit) as cikis:
        ovm.main([SORGU])
    assert cikis.value.code == ovm.EKSIK_CIKIS == 3
    cikti = capsys.readouterr()
    assert cikti.out.startswith("SONUÇ EKSİK: github-arama taranamadı") and "o/hn" in cikti.out
    with pytest.raises(SystemExit):
        ovm.main([SORGU, "--json"])
    veri = json.loads(capsys.readouterr().out)
    assert veri["eksik"] is True and veri["eksik_nedenleri"] == ["github-arama taranamadı"]


def test_tam_sonuc_eksik_degil_cikis_0(monkeypatch, capsys):
    sahte_ag(monkeypatch, _hn_getir)
    ovm.main([SORGU, "--json"])
    veri = json.loads(capsys.readouterr().out)
    assert veri["eksik"] is False and veri["eksik_nedenleri"] == []


CUMLE = "I need a command line tool that checks markdown files for broken links in docs"


def test_istenen_model_yolu_dusunce_eksik_kapatilinca_degil(monkeypatch):
    sahte_ag(monkeypatch)

    def dusen(*_a, **_k):
        raise ovm.km.ModelYok("codex 1")

    monkeypatch.setattr(ovm.km, "oneri", dusen)
    sonuc = ovm.tara(CUMLE)
    assert sonuc["eksik"] and "model yolu kullanılamadı: codex 1" in sonuc["eksik_nedenleri"]
    assert not ovm.tara(CUMLE, model=False)["eksik"]  # --modelsiz bir seçim, eksik değil


def test_aday_yokken_taranamayan_kaynak_eksiktir(monkeypatch):
    sahte_ag(monkeypatch, ogeler=[])
    sonuc = ovm.tara(SORGU, model=False)
    assert not sonuc["adaylar"] and "hn taranamadı" in sonuc["eksik_nedenleri"]


@pytest.mark.parametrize(
    ("argv", "ileti"),
    [
        (["!!!"], "arama terimi"),
        (["the for a"], "arama terimi"),
        (["a" * 1001], "en çok 1000"),
        ([], "yalnız biri"),
        (["   "], "yalnız biri"),
        ([SORGU, "--kol", "yokkol"], "bilinmeyen kol"),
    ],
)
def test_komut_satiri_reddeder(argv, ileti, capsys):
    with pytest.raises(SystemExit) as cikis:
        ovm.main(argv)
    assert cikis.value.code == 2 and ileti in capsys.readouterr().err


def test_kelimeler_tekil_ve_sirali():
    assert temel.kelimeler("lint Markdown lint docs markdown") == ["lint", "markdown", "docs"]


def _yasiyor(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _torun_pidi(dosya) -> int:
    for _ in range(100):
        if dosya.exists() and dosya.read_text().strip():
            return int(dosya.read_text())
        time.sleep(0.02)
    raise AssertionError("torun başlamadı")


def _bitmesini_bekle(pid: int) -> bool:
    for _ in range(150):
        if not _yasiyor(pid):
            return True
        time.sleep(0.02)
    return False


def test_zaman_asiminda_alt_surec_grubu_torunlariyla_kapanir(tmp_path):
    """Codex bir node sarmalayıcısıdır, asıl ikiliyi başlatır: yalnız doğrudan çocuk öldürülürse
    torun aboneliği kullanmayı sürdürür (çalışma zamanı B5)."""
    dosya = tmp_path / "torun"
    komut = ["sh", "-c", f"sleep 6 & echo $! > {dosya}; wait"]
    bas = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        calistir(komut, zaman_asimi=0.5)
    assert time.monotonic() - bas < 4, "grup kapanmadı: torun bitene dek beklendi"
    assert _bitmesini_bekle(_torun_pidi(dosya)), "torun süreç öksüz kaldı"


def test_kesintide_kosan_alt_surecler_oldurulur(tmp_path):
    dosya = tmp_path / "torun"
    hata: list[BaseException] = []

    def kos():
        try:
            calistir(["sh", "-c", f"sleep 6 & echo $! > {dosya}; wait"], zaman_asimi=60)
        except subprocess.CalledProcessError as h:
            hata.append(h)

    is_ = threading.Thread(target=kos)
    is_.start()
    torun = _torun_pidi(dosya)
    cocuklari_oldur()
    is_.join(3)
    assert not is_.is_alive() and hata and _bitmesini_bekle(torun)


def test_ctrl_c_traceback_basmaz_cocuklari_oldurur_130(monkeypatch, capsys):
    olduruldu, cikis = [], []

    def kesik(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(ovm, "tara", kesik)
    monkeypatch.setattr(ovm, "cocuklari_oldur", lambda: olduruldu.append(1))
    monkeypatch.setattr(ovm.os, "_exit", cikis.append)
    ovm.main([SORGU])
    assert cikis == [130] and olduruldu == [1]
    hata = capsys.readouterr().err
    assert "kesildi" in hata and "Traceback" not in hata


def test_havuz_kesintide_bekleyen_isi_iptal_eder_beklemez():
    baslayan = []

    def yavas(n):
        baslayan.append(n)
        time.sleep(1)

    bas, gelecekler = time.monotonic(), []
    with pytest.raises(KeyboardInterrupt), kk.havuz(1) as havuz:
        gelecekler = [havuz.submit(yavas, n) for n in range(5)]
        raise KeyboardInterrupt
    assert time.monotonic() - bas < 0.5 and all(g.cancelled() for g in gelecekler[1:])


def test_model_suresi_en_cok_60_sn_ve_beklerken_ilerleme(monkeypatch, capsys):
    assert ovm.km.ZAMAN_ASIMI <= 60
    monkeypatch.setattr(ovm.km, "BEKLEME_ARALIGI", 0.05)
    monkeypatch.setitem(kk.ILERLEME, "bas", time.monotonic())

    def yavas_sor(_istem):
        time.sleep(0.3)
        raise ovm.km.ModelYok("süre kutusu doldu (60 sn)")

    monkeypatch.setattr(ovm.km, "oneri", lambda s, sor: yavas_sor(s))
    sonuc = ovm.km.genislet(CUMLE, lambda q: {"adaylar": [], "taranamadi": {}, "model": ""})
    assert "kullanılamadı" in sonuc["model"]
    assert capsys.readouterr().err.count("model cevabı bekleniyor") >= 2


def _kota_ag(monkeypatch, hata):
    cagri, uyku = [], []

    def getir(url, basliklar=None):
        cagri.append(url)
        if len(cagri) == 1:
            raise hata
        return "{}"

    monkeypatch.setattr(ag, "kurulu", lambda: False)
    monkeypatch.setattr(ag, "getir", getir)
    monkeypatch.setattr(ag.time, "sleep", uyku.append)
    return cagri, uyku


def test_429_retry_aftera_uyar_once_stderre_yazar(monkeypatch, capsys):
    cagri, uyku = _kota_ag(monkeypatch, Taranamadi("HTTP Error 429: Too Many Requests", 7))
    assert ag.github("repos/o/r") == "{}" and len(cagri) == 2 and uyku == [7]
    assert "GitHub kotası: 7 sn bekleniyor" in capsys.readouterr().err


def test_ikincil_kota_yeniden_denenir_retry_after_tavanli(monkeypatch):
    hata = Taranamadi("HTTP Error 403: You have exceeded a secondary rate limit", 600)
    _, uyku = _kota_ag(monkeypatch, hata)
    assert ag.github("repos/o/r/readme", ham=True) == "{}" and uyku == [ag.KOTA_TAVANI]
    _, uyku = _kota_ag(monkeypatch, Taranamadi("HTTP Error 404: Not Found"))
    with pytest.raises(Taranamadi):
        ag.github("repos/o/r")
    assert uyku == []


def test_retry_after_basligi_http_hatasindan_okunur(monkeypatch):
    basliklar = email.message.Message()
    basliklar["Retry-After"] = "12"
    hata = urllib.error.HTTPError("https://x.invalid", 429, "Too Many", basliklar, None)

    def kota(*_a, **_k):
        raise hata

    monkeypatch.setattr(ag.urllib.request, "urlopen", kota)
    with pytest.raises(Taranamadi) as yakalanan:
        ag.getir("https://api.github.com/repos/o/r")
    assert yakalanan.value.bekle == 12.0 and ag._retry_after(OSError("x")) is None


def test_gh_hata_iletisinde_once_neden(monkeypatch):
    def zaman_asimi(*_a, **_k):
        raise subprocess.TimeoutExpired(["gh", "api", "-X", "GET", "x" * 300], 20)

    monkeypatch.setattr(ag, "kurulu", lambda: True)
    monkeypatch.setattr(ag, "gh", zaman_asimi)
    with pytest.raises(Taranamadi) as hata:
        ag.github("repos/o/r")
    assert str(hata.value).startswith(f"zaman aşımı ({ag.ZAMAN_ASIMI} sn) (gh api repos/o/r)")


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
