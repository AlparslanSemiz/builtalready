"""İhtiyaç metni: kurucu awesome parçalarını kaynak dizininden, tldr ve Debian'ı sahte ağdan alıp
küçük dosya kurar (arşiv yolu kaçamaz), arama katalogla ayrı listelerin RRF'sini verir; dosya
yoksa yalnız katalog ve not."""

import bz2
import contextlib
import io
import lzma
import sqlite3
import zipfile

import pytest

from omurga.kesif import ihtiyac as ki
from omurga.kesif import ihtiyac_arsiv as arsiv
from omurga.kesif import ihtiyac_kur as kur
from omurga.kesif import katalog_kur, kaynak_dizinle, kaynak_kur
from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Taranamadi, Uygulanamaz
from omurga.kesif.kaynak_okur import Satir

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
    katalog_kur.yaz(katalog, KATALOG, {}, {})
    yarim = tmp_path / "ihtiyac.yarim"
    with contextlib.closing(sqlite3.connect(yarim)) as y:
        y.executescript(kur.HAM)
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
        z.writestr("pages.en/linux/fzf.md", "> " + "x" * arsiv.TLDR_SAYFA_AZAMI)  # sınırı aşar
    return tampon.getvalue()


def _agsiz(*_: object, **__: object) -> str:
    raise Taranamadi("sınamada ağ yok")


class SahteAg:
    """Debian ve tldr cevapları (sahte ağ)."""

    def bayt(self, url: str, basliklar: dict, azami: int) -> bytes:
        assert "lonca" not in basliklar["User-Agent"] and azami == kur.ARSIV_AZAMI
        if url == kur.KAYNAK:
            return lzma.compress(SOURCES.encode())
        return bz2.compress(CEVIRI.encode()) if url == kur.CEVIRI else _zip()


def _dizin(yol):
    """İki hub'da b/notes (aynı parça bir kez), GitHub dışı madde ve katalog dışı depo."""
    with contextlib.closing(kaynak_kur.ac(yol)) as b:
        for hub in ("x/awesome-a", "y/awesome-b"):
            satirlar = [
                Satir(
                    f"Apps › {hub}",
                    "https://h#a",
                    "notes",
                    "https://github.com/b/notes",
                    "Plain notes",
                ),
                Satir("Apps", "https://h#a", "site", "https://site.example", "a site"),
                Satir("Apps", "https://h#a", "yok", "https://github.com/yok/yok", "x"),
            ]
            kd.yaz(b, hub, kd.Hub(hub, "https://h", "k", ""), satirlar)
        kaynak_dizinle.dizinle(b, yol.with_name("katalog-yok.db"))
    return yol


def _kur(monkeypatch, katalog, cikis) -> str:
    monkeypatch.setattr(kur, "getir_bayt", SahteAg().bayt)
    return kur.kur(cikis, katalog, _dizin(katalog.with_name("dizin.db")))


def _metin(cikis) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(cikis)) as s:
        return s.execute("SELECT ad, kaynak, metin FROM metin ORDER BY ad, kaynak").fetchall()


def test_kurucu_awesome_dizinden_tldr_ve_debian_agdan(dosyalar, monkeypatch):
    _, katalog = dosyalar
    cikis = katalog.with_name("yeni.db")
    assert "3 (depo, kaynak)" in _kur(monkeypatch, katalog, cikis)
    assert not list(katalog.parent.glob(".*.ham"))  # geçici ham dosya kalmadı
    satirlar = _metin(cikis)  # kötü yollu ve büyük tldr sayfası yok, katalog dışı depo yok
    assert [s[:2] for s in satirlar] == [
        ("b/notes", "awesome"),
        ("junegunn/fzf", "debian"),
        ("junegunn/fzf", "tldr"),
    ]
    assert satirlar[0][2].splitlines() == ["Apps", "Plain notes", "notes", "x/awesome-a",
                                           "y/awesome-b"]  # fmt: skip
    assert satirlar[1][2] == "general-purpose fuzzy finder"
    assert satirlar[2][2] == "Interactive filter program."
    with pytest.raises(SystemExit, match="kaynak-kur"):
        kur.kur(cikis, katalog, katalog.with_name("dizin-yok.db"))


def test_arsiv_siniri_ve_yarim_arsiv_taranamadi(monkeypatch):
    monkeypatch.setattr(arsiv, "ACIK_AZAMI", 10)
    with pytest.raises(Taranamadi, match="sınır"):
        arsiv.ac(lzma.compress(b"x" * 100), lzma.LZMADecompressor())
    with pytest.raises(Taranamadi):
        arsiv.ac(bz2.compress(b"abc")[:-4], bz2.BZ2Decompressor())
    with pytest.raises(Taranamadi, match="tldr"):
        list(arsiv.tldr_sayfalari(b"zip degil"))


def test_tara_katalog_kaynagi_ihtiyac_metniyle_atif_ve_not(dosyalar, monkeypatch):
    """`once_var_mi` bağlantısı: katalog kaynağı tarifle kaynaşır, tabloda tarif notu ve atfı;
    ihtiyaç dosyası yoksa katalog yine bakılır, not ölçümü bozmaz."""
    ihtiyac, katalog = dosyalar
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac))
    monkeypatch.setattr(ovm.kk, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(ovm, "github", _agsiz)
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


@pytest.mark.parametrize("bozma", ["kesik", "sema", "tur"])
def test_bozuk_kesik_ya_da_yanlis_semali_dosya_aramayi_dusurmez(dosyalar, monkeypatch, bozma):
    """Bozuk ihtiyaç dosyası: yalnız katalog + not (uygulanamaz); soru ölçülemez olmaz."""
    ihtiyac, katalog = dosyalar
    if bozma == "kesik":
        ihtiyac.write_bytes(ihtiyac.read_bytes()[:3000])
    else:
        with contextlib.closing(sqlite3.connect(ihtiyac)) as s:
            if bozma == "sema":
                s.execute("DROP TABLE tarif")
            else:  # ad sayı, kimlik metin: yanlış türlü satır düşer, çökme yok
                s.execute("UPDATE metin SET ad = 7, katalog_id = 'x' WHERE kaynak = 'awesome'")
            s.commit()
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac))
    notlar: dict[str, str] = {}
    adaylar = ki.katalog_tara("fuzzy finder", notlar)
    assert adaylar and "a/finder-kit" in [a["ad"] for a in adaylar]
    assert (ki.NOT_ANAHTARI in notlar) == (bozma != "tur")


def test_cikis_bagsa_hedef_ezilmez_gecici_dosya_kalmaz(dosyalar, monkeypatch):
    _, katalog = dosyalar
    cikis = katalog.with_name("yeni.db")
    hedef = katalog.with_name("baska.txt")
    hedef.write_text("dokunma")
    cikis.symlink_to(hedef)
    _kur(monkeypatch, katalog, cikis)
    assert hedef.read_text() == "dokunma" and not cikis.is_symlink() and _metin(cikis)
    assert not list(katalog.parent.glob(".*.tmp")) and not list(katalog.parent.glob(".*.ham"))


def test_hata_iletisine_dis_metin_sizmaz():
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("pages.en/common/GIZLI-ICERIK.md", "x" * 100)
    with pytest.raises(Taranamadi) as hata:
        # yerel başlıktaki ad merkez dizinle uyuşmaz: zipfile iletisi iki adı da taşır
        list(arsiv.tldr_sayfalari(tampon.getvalue().replace(b"ICERIK.md", b"ICERIX.md", 1)))
    assert "GIZLI" not in str(hata.value)
    with pytest.raises(Taranamadi) as hata:
        arsiv.ac(b"GIZLI-ICERIK" * 10, lzma.LZMADecompressor())
    assert "GIZLI" not in str(hata.value)


def test_model_yolu_alt_sorgulari_da_ihtiyac_metniyle_ozyinelemesiz(dosyalar, monkeypatch):
    """Model açık: alt sorgu katalog kaynağından (ihtiyaç metniyle) geçer, modele dönmez; aday tek
    satır. İhtiyaç yokken ve `--modelsiz` (model=False) iken de tarama sürer."""
    ihtiyac, katalog = dosyalar
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac))
    monkeypatch.setattr(ovm.kk, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(ovm, "github", _agsiz)
    monkeypatch.setattr(ovm.kk, "getir", lambda *a, **k: "{}")
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    cumle = "I want an interactive tool to pick files from a long list with fuzzy matching"
    sorulan: list[str] = []

    def oneri(sorgu: str, sor: object = None) -> ovm.km.Cevap:
        sorulan.append(sorgu)
        assert sorulan.count(sorgu) == 1, "özyineleme: alt sorgu yeniden modele gitti"
        return ovm.km.Cevap({"queries": ["fuzzy finder"], "names": ["fzf"]}, "", "codex", [])

    monkeypatch.setattr(ovm.km, "oneri", oneri)
    sonuc = ovm.tara(cumle)
    adlar = [a["ad"] for a in sonuc["adaylar"]]
    assert sorulan == [cumle] and adlar.count("junegunn/fzf") == 1 and "model" in sonuc["model"]
    assert "model" in sonuc["bakilan_kaynaklar"]
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac.with_name("yok.db")))
    sorulan.clear()
    sonuc = ovm.tara(cumle)  # ihtiyaç yok: alt sorgunun notu da üst sonuca geçer
    assert ki.NOT_ANAHTARI in sonuc["taranamadi"] and "junegunn/fzf" in [
        a["ad"] for a in sonuc["adaylar"]
    ]
    sonuc = ovm.tara(cumle, model=False)
    assert "kapalı" in sonuc["model"] and "ossinsight-katalog" in sonuc["bakilan_kaynaklar"]


def test_xz_bellek_siniri_kurucuda_verilir(monkeypatch):
    monkeypatch.setattr(kur, "getir_bayt", SahteAg().bayt)
    monkeypatch.setattr(arsiv, "XZ_BELLEK", 1 << 20)
    with contextlib.closing(sqlite3.connect(":memory:")) as y:
        y.executescript(kur.HAM)
        with pytest.raises(Taranamadi, match="açılamadı"):
            kur.debian_topla(y)


def test_birlestirme_parcalari_once_sinirlar_cikti_ayni(dosyalar, monkeypatch):
    """60 × 2000 karakterlik parça: önce birleştirip sonra kesmek SQLite uzunluk sınırına takılır
    (burada 50 bin); sınırlı birleştirme sıralı birleşimin ilk 6000 karakterini aynen verir."""
    _, katalog = dosyalar
    yarim, cikis = katalog.with_name("p.yarim"), katalog.with_name("p.db")
    parcalar = [f"{i:02d}" + "x" * 1998 for i in range(60)]
    with contextlib.closing(sqlite3.connect(yarim)) as y:
        y.executescript(kur.HAM)
        ters = [(p,) for p in reversed(parcalar)]  # ekleme sırası değil, parça sırası
        y.executemany("INSERT INTO ham VALUES ('b/notes', 'awesome', ?)", ters)
        y.commit()
    asil = sqlite3.connect

    def sinirli(*a, **k):
        baglanti = asil(*a, **k)
        baglanti.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 50_000)
        return baglanti

    monkeypatch.setattr(kur.sqlite3, "connect", sinirli)
    kur.yaz(cikis, yarim, katalog, {})
    monkeypatch.setattr(kur.sqlite3, "connect", asil)
    assert _metin(cikis) == [("b/notes", "awesome", "\n".join(sorted(parcalar))[:6000])]


def test_yazim_hatasinda_gecici_dosya_kalmaz(dosyalar):
    _, katalog = dosyalar
    bos = katalog.with_name("bos.yarim")
    sqlite3.connect(bos).close()  # `ham` tablosu yok: birleştirme hata verir
    with pytest.raises(sqlite3.OperationalError):
        kur.yaz(katalog.with_name("h.db"), bos, katalog, {})
    assert not list(katalog.parent.glob(".*.tmp")) and not katalog.with_name("h.db").exists()


def test_katalog_azami_kesimi(dosyalar, monkeypatch):
    monkeypatch.setattr(ki, "KATALOG_AZAMI", 1)
    assert len(ki.ihtiyac_ara([{"fuzzy"}], None, *dosyalar)) == 1


def test_bozuk_indeks_metni_nota_sizmaz(dosyalar, monkeypatch):
    ihtiyac, katalog = dosyalar
    with contextlib.closing(sqlite3.connect(ihtiyac)) as s:
        s.executescript('DROP TABLE metin; CREATE VIEW metin AS SELECT * FROM "DIS-METIN-GIZLI";')
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    monkeypatch.setenv("LONCA_IHTIYAC", str(ihtiyac))
    notlar: dict[str, str] = {}
    assert ki.katalog_tara("fuzzy finder", notlar)
    assert "bozuk" in notlar[ki.NOT_ANAHTARI] and "GIZLI" not in notlar[ki.NOT_ANAHTARI]


def test_yarim_dizinden_turetilmez(dosyalar, monkeypatch):
    """Dizinlenmemiş (kurulumu bitmemiş, ör. `.kur` kopyası) kaynak dizininden ihtiyaç metni
    türetilmez: açık iletiyle durur; ilerleme dosyası bırakılmaz."""
    _, katalog = dosyalar
    yarim = katalog.with_name("yarim.db")
    with contextlib.closing(kaynak_kur.ac(yarim)) as b:
        kd.yaz(b, "h", kd.Hub("h", "https://h", "k", ""), [])
        b.commit()
    monkeypatch.setattr(kur, "getir_bayt", SahteAg().bayt)
    once = set(katalog.parent.iterdir())
    with pytest.raises(SystemExit, match="yarım"):
        kur.kur(katalog.with_name("yeni.db"), katalog, yarim)
    assert set(katalog.parent.iterdir()) == once
