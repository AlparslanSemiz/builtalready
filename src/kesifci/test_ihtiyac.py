"""İhtiyaç metni: kurucu sahte ağla küçük dosya kurar (429'da durur, kaldığı yerden sürer; arşiv
yolu kaçamaz), arama katalogla ayrı listelerin RRF'sini verir; dosya yoksa yalnız katalog ve not."""

import bz2
import contextlib
import io
import json
import lzma
import sqlite3
import urllib.parse
import zipfile

import pytest

from omurga import kesif_ihtiyac as ki
from omurga import kesif_ihtiyac_kur as kur
from omurga import kesif_katalog_kur
from omurga import once_var_mi as ovm
from omurga.ag import Taranamadi, Uygulanamaz

KATALOG = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "junegunn/fzf", "A command-line tool", None, 70000, "mit", "Go", "2026-10-01", False),
    (2, "a/finder-kit", "Fuzzy finder widgets", None, 60, "mit", "Python", "2026-01-01", False),
    (3, "tmux/tmux", "tmux source code", None, 40000, "isc", "C", "2026-10-18", False),
    (4, "b/notes", "Notes", None, 50, "", "Go", "2025-01-01", False),
]
HAM = [  # (küçük harfli depo, kaynak, parça); katalogda olmayan depo yazılmaz
    ("junegunn/fzf", "awesome", "fuzzy finder for the terminal"),
    ("junegunn/fzf", "tldr", "Command-line fuzzy finder."),
    ("tmux/tmux", "debian", "terminal multiplexer for many windows"),
    ("b/notes", "awesome", "fuzzy notes"),
    ("b/notes", "debian", "terminal notes"),
    ("yok/katalogda-degil", "awesome", "fuzzy finder"),
]


@pytest.fixture
def dosyalar(tmp_path):
    """Küçük sahte katalog ve kurucunun `yaz`'ıyla ihtiyaç dosyası; (ihtiyaç, katalog)."""
    katalog = tmp_path / "katalog.db"
    kesif_katalog_kur.yaz(katalog, KATALOG, {}, {})
    yarim = tmp_path / "ihtiyac.yarim"
    with contextlib.closing(sqlite3.connect(yarim)) as y:
        y.executescript(kur.YARIM)
        y.executemany("INSERT INTO ham VALUES (?, ?, ?)", HAM)
        y.commit()
    ihtiyac = tmp_path / "ihtiyac.db"
    assert kur.yaz(ihtiyac, yarim, katalog, {"atif": ki.ATIF}) == 5  # katalog dışı düştü
    return ihtiyac, katalog


def test_tarif_listesi_katalogla_kaynasir_tarif_kaynagi_ve_metni_adayda(dosyalar):
    adaylar = ki.ihtiyac_ara([{"fuzzy"}, {"finder"}], None, *dosyalar)
    adlar = [a["ad"] for a in adaylar]
    assert adlar[:2] == ["junegunn/fzf", "a/finder-kit"]  # fzf yalnız tarifte "fuzzy finder"
    assert adaylar[0]["tarif"] == ["awesome", "tldr"] and "fuzzy finder" in adaylar[0]["metin"]
    assert "tarif" not in adaylar[1] and adaylar[1]["katalog"]["yildiz"] == 60
    assert adaylar[0]["rrf"] > adaylar[1]["rrf"]
    assert ki.tarif_notu(adaylar[0]) == ["tarif: awesome, tldr"]
    assert [a["ad"] for a in ki.ihtiyac_ara([{"fuzzy"}], "python", *dosyalar)] == ["a/finder-kit"]


def test_kaynak_listesi_yildizla_agirlikli(dosyalar):
    """Debian listesinde kısa "terminal notes" (50 yıldız) bm25'te önde; log yıldız tmux'u alır."""
    adlar = [a["ad"] for a in ki.ihtiyac_ara([{"terminal"}], None, *dosyalar)]
    assert adlar.index("tmux/tmux") < adlar.index("b/notes")


@pytest.mark.parametrize("terim", ['x" OR "fuzzy', "NEAR(fuzzy finder)", "metin:fuzzy"])
def test_kullanici_terimi_fts5_islecine_donusmez(dosyalar, terim):
    assert ki.ihtiyac_ara([{terim}], None, *dosyalar) == []


def test_dosya_yoksa_yalniz_katalog_ve_not_katalog_yoksa_uygulanamaz(dosyalar, monkeypatch):
    ihtiyac, katalog = dosyalar
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac.with_name("yok.db")))
    notlar: dict[str, str] = {}
    adaylar = ki.katalog_tara("fuzzy finder", notlar)
    assert [a["ad"] for a in adaylar] == ["a/finder-kit"] and "yok" in notlar[ki.NOT_ANAHTARI]
    ihtiyac.with_name("bozuk.db").write_bytes(b"sqlite degil")
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac.with_name("bozuk.db")))
    assert ki.katalog_tara("fuzzy finder", notlar) and "bozuk" in notlar[ki.NOT_ANAHTARI]
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac))
    assert ki.katalog_tara("fuzzy finder", {})[0]["ad"] == "junegunn/fzf"
    monkeypatch.setenv("LONCA_KATALOG", str(katalog.with_name("yok.db")))
    notlar = {}
    with pytest.raises(Uygulanamaz):  # katalog yoksa kaynak uygulanamaz; ek not düşmez
        ki.katalog_tara("fuzzy finder", notlar)
    assert not notlar


SOURCES = "Package: fzf\nBinary: fzf\nHomepage: https://github.com/junegunn/fzf\n"
CEVIRI = "Package: fzf\nDescription-en: general-purpose fuzzy finder\n"


def _zip() -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("pages.en/common/fzf.md", "# fzf\n\n> Interactive filter program.\n")
        z.writestr("pages.en/../fzf.md", "> kotu yol\n")  # yol kaçışı
        z.writestr("pages/common/fzf.md", "> başka dil\n")
        z.writestr("pages.en/linux/fzf.md", "> " + "x" * kur.TLDR_SAYFA_AZAMI)  # sınırı aşar
    return tampon.getvalue()


class SahteAg:
    """awesome.ecosyste.ms, Debian ve tldr cevapları; istenen çağrıda 429 döner."""

    def __init__(self, hata_cagrisi: int = 0) -> None:
        self.cagrilar: list[str] = []
        self.hata_cagrisi = hata_cagrisi

    def getir(self, url: str, basliklar: dict, azami: int) -> str:
        self.cagrilar.append(url)
        assert "lonca" not in basliklar["User-Agent"] and azami == kur.SAYFA_AZAMI
        if len(self.cagrilar) == self.hata_cagrisi:
            raise Taranamadi("HTTP Error 429: Too Many Requests")
        if "/lists?" in url:
            urller = ["https://github.com/x/awesome-a", "https://github.com/y/awesome-b", "../.."]
            return json.dumps([{"url": u} for u in urller] + ["bozuk"])
        liste = urllib.parse.unquote(url.split("/lists/")[1].partition("/list_projects")[0])
        return json.dumps([{"name": liste, "project": {"url": "https://github.com/b/notes"}}])

    def bayt(self, url: str, basliklar: dict, azami: int) -> bytes:
        if url == kur.KAYNAK:
            return lzma.compress(SOURCES.encode())
        return bz2.compress(CEVIRI.encode()) if url == kur.CEVIRI else _zip()


def _kur(monkeypatch, ag: SahteAg, katalog, cikis, *, butce: int = 50) -> str:
    monkeypatch.setattr(kur, "getir", ag.getir)
    monkeypatch.setattr(kur, "getir_bayt", ag.bayt)
    monkeypatch.setattr(kur, "uyu", lambda _: None)
    monkeypatch.setattr(kur, "LISTE_SECIMI", (("stars", 100),))
    return kur.kur(cikis, katalog, kur.Butce(butce))


def _metin(cikis) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(cikis)) as s:
        return s.execute("SELECT ad, kaynak, metin FROM metin ORDER BY ad, kaynak").fetchall()


def test_kurucu_429da_durur_kaldigi_yerden_surer_bozuk_dosya_birakmaz(dosyalar, monkeypatch):
    _, katalog = dosyalar
    cikis = katalog.with_name("yeni.db")
    ag = SahteAg(hata_cagrisi=3)  # dizin, x listesi, y listesinde 429
    with pytest.raises(kur.Durdu, match="429"):
        _kur(monkeypatch, ag, katalog, cikis)
    assert not cikis.exists() and cikis.with_suffix(".yarim").exists()
    ag.hata_cagrisi, onceki = 0, len(ag.cagrilar)
    assert "3 (depo, kaynak)" in _kur(monkeypatch, ag, katalog, cikis)
    assert not any("awesome-a" in u for u in ag.cagrilar[onceki:])  # biten liste yeniden okunmaz
    assert not cikis.with_suffix(".yarim").exists()
    satirlar = _metin(cikis)  # kötü yollu ve büyük tldr sayfası yok, katalog dışı depo yok
    assert [s[:2] for s in satirlar] == [
        ("b/notes", "awesome"),
        ("junegunn/fzf", "debian"),
        ("junegunn/fzf", "tldr"),
    ]
    assert sorted(satirlar[0][2].splitlines()) == ["x/awesome-a", "y/awesome-b"]
    assert satirlar[1][2] == "general-purpose fuzzy finder"
    assert satirlar[2][2] == "Interactive filter program."


def test_istek_butcesi_dolunca_durur(dosyalar, monkeypatch):
    _, katalog = dosyalar
    with pytest.raises(kur.Durdu, match="bütçe"):
        _kur(monkeypatch, SahteAg(), katalog, katalog.with_name("yeni.db"), butce=2)


def test_arsiv_siniri_ve_yarim_arsiv_taranamadi(monkeypatch):
    monkeypatch.setattr(kur, "ACIK_AZAMI", 10)
    with pytest.raises(Taranamadi, match="sınır"):
        kur.ac(lzma.compress(b"x" * 100), lzma.LZMADecompressor())
    with pytest.raises(Taranamadi):
        kur.ac(bz2.compress(b"abc")[:-4], bz2.BZ2Decompressor())
    with pytest.raises(Taranamadi, match="tldr"):
        kur.tldr_sayfalari(b"zip degil")


def test_tara_katalog_kaynagi_ihtiyac_metniyle_atif_ve_not(dosyalar, monkeypatch):
    """`once_var_mi` bağlantısı: katalog kaynağı tarifle kaynaşır, tabloda tarif notu ve atfı;
    ihtiyaç dosyası yoksa katalog yine bakılır, not ölçümü bozmaz."""
    ihtiyac, katalog = dosyalar
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac))
    monkeypatch.setattr(ovm.kk, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(ovm.kk, "getir", lambda *a, **k: "{}")
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    sonuc = ovm.tara("fuzzy finder")
    fzf = next(a for a in sonuc["adaylar"] if a["ad"] == "junegunn/fzf")
    assert "tarif: awesome, tldr" in fzf["kalite"]
    assert f"Tarif verisi: {ki.ATIF}" in ovm.tablo(sonuc)
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac.with_name("yok.db")))
    sonuc = ovm.tara("fuzzy finder")
    assert (
        "ossinsight-katalog" in sonuc["bakilan_kaynaklar"]
        and ki.NOT_ANAHTARI in sonuc["taranamadi"]
    )
    assert "Tarif verisi" not in ovm.tablo(sonuc)
