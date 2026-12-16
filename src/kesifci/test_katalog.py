"""Yerel katalog: üretici küçük sahte FTS5 dosyası kurar, okuyucu bulur; dosya yoksa uygulanamaz,
bozuksa taranamadı; kullanıcı terimi FTS5 işleci olamaz; canlı değer bayat katalog değerinden önce;
üretici HF hız sınırında geri çekilir, var olan parçayı atlar."""

import pathlib
import sqlite3

import pytest

from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Uygulanamaz

SATIRLAR = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "tmux/tmux", "tmux source code", None, 40000, "isc", "C", "2026-10-18 06:54:56", False),
    (2, "a/sandbox-kit", "Process sandbox for Linux", "linux sandbox", 900, "mit", "Go", "2025", 0),
    (3, "b/linux-notes", "Notes on Linux", "linux", 90000, "", "Python", "2026-01-01", True),
    (4, "../kotu", "Terminal multiplexer", None, 99999, "mit", "C", "2026-01-01", False),
]
BREW = [["tmux", "Terminal multiplexer", "tmux/tmux", 70000, "formula"]]


def katalog_kur(dizin):
    """Üreticiyle küçük sahte katalog (sınama makinedeki gerçek kataloğa bağlı olmaz)."""
    yol = dizin / "katalog.db"
    sayi = kur.yaz(yol, SATIRLAR, kur.brew_eslemesi(BREW), {"kaynak": kc.ATIF})
    assert sayi == len(SATIRLAR) and not yol.with_suffix(".tmp").exists()
    return yol


def adlar(adaylar):
    return [a["ad"] for a in adaylar]


def test_homebrew_anlatimi_ve_konu_bulur_kotu_ad_aday_olmaz(tmp_path):
    yol = katalog_kur(tmp_path)
    assert adlar(kc.katalog_ara([{"multiplexer"}], None, yol)) == ["tmux/tmux"]  # ../kotu düştü
    bulunan = kc.katalog_ara([{"linux"}, {"sandbox"}], None, yol)
    assert adlar(bulunan) == ["a/sandbox-kit", "b/linux-notes"]  # bm25 yıldızı yener
    assert adlar(kc.katalog_ara([{"linux"}], "go", yol)) == ["a/sandbox-kit"]  # dil süzgeci
    aday = bulunan[0]
    assert aday["yildiz"] == "?" and aday["katalog"]["yildiz"] == 900
    assert aday["konular"] == ["linux", "sandbox"] and "Process sandbox" in aday["metin"]


@pytest.mark.parametrize(
    "terim", ['x" OR "linux', "linux*", "NEAR(linux sandbox)", "ad:linux", '"']
)
def test_kullanici_terimi_fts5_islecine_donusmez(tmp_path, terim):
    yol = katalog_kur(tmp_path)
    kc.katalog_ara([{terim}], None, yol)  # sözdizimi hatası yok: tırnaklı dizge
    assert kc.fts_ifadesi([{'x" OR "linux'}]) == '"x"" OR ""linux"'
    assert kc.katalog_ara([{'x" OR "linux'}], None, yol) == []  # VEYA işleci değil, terim


def test_dosya_yoksa_ya_da_bozuksa_uygulanamaz_yeniden_uret_notu(tmp_path):
    with pytest.raises(Uygulanamaz):
        kc.katalog_ara([{"linux"}], None, tmp_path / "yok.db")
    bozuk = tmp_path / "bozuk.db"
    bozuk.write_bytes(b"SQLite format 3\x00" + b"\xff" * 200)
    eski = tmp_path / "eski.db"
    sqlite3.connect(eski).execute("CREATE TABLE repo(ad TEXT)").connection.close()  # eski şema
    for yol in (bozuk, eski):
        with pytest.raises(Uygulanamaz, match="katalog bozuk: yeniden üret"):
            kc.katalog_ara([{"linux"}], None, yol)


def test_baglanti_kapanir(tmp_path, monkeypatch):
    yol, kapanan = katalog_kur(tmp_path), []
    gercek = sqlite3.connect

    class Izli:
        def __init__(self, *a, **k):
            self.b = gercek(*a, **k)

        def execute(self, *a):
            return self.b.execute(*a)

        def close(self):
            kapanan.append(True)
            self.b.close()

    monkeypatch.setattr(kc.sqlite3, "connect", Izli)
    kc.katalog_ara([{"linux"}], None, yol)
    assert kapanan == [True]


def test_canli_deger_once_bayat_yalniz_bos_hucreye_silinmis_duser():
    canli = {"ad": "x/y", "yildiz": 5, "lisans": "MIT", "son_itme": "2026-12-01"}
    canli["katalog"] = {"yildiz": 3, "son_itme": "2026-01-01", "lisans": "yok", "arsiv": True}
    bayat = {"ad": "a/b", "yildiz": "?", "lisans": "?", "son_itme": "?", "arsiv": False}
    bayat["katalog"] = {"yildiz": 9, "son_itme": "2025-01-01", "lisans": "MIT", "arsiv": True}
    silinmis = {"ad": "s/z", "yildiz": "?", "katalog": bayat["katalog"]}
    adaylar = {"x/y": canli, "a/b": bayat, "s/z": silinmis}
    kc.katalogdan_doldur(adaylar, {"repos/s/z": "gh: Not Found (HTTP 404)"})
    assert list(adaylar) == ["x/y", "a/b"]
    assert (canli["yildiz"], canli["lisans"], kc.katalog_notu(canli)) == (5, "MIT", [])
    assert (bayat["yildiz"], bayat["lisans"], bayat["arsiv"]) == (9, "MIT", True)
    assert kc.katalog_notu(bayat) == ["ölçüler katalogdan (bayat)"] and "katalog" not in bayat
    assert kc.katalog_notu(bayat) == ["ölçüler katalogdan (bayat)"]  # okumak alanı silmez


@pytest.mark.usefixtures("bos_ag")
def test_tara_katalogu_kaynak_sayar_yoksa_olcumu_bozmaz(monkeypatch, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(katalog_kur(tmp_path)))
    sonuc = ovm.tara("terminal multiplexer")
    assert "ossinsight-katalog" in sonuc["bakilan_kaynaklar"]
    assert sonuc["adaylar"][0]["ad"] == "tmux/tmux"
    assert f"Katalog verisi: {kc.ATIF}" in ovm.tablo(sonuc)  # ODC-BY atfı
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "yok.db"))
    sonuc = ovm.tara("terminal multiplexer")
    assert "ossinsight-katalog" in sonuc["uygulanamaz"]
    assert not [k for k in sonuc["taranamadi"] if "/" not in k and "katalog" in k]


class SahteDuck:
    """İlk çağrıda HF hız sınırı (429), sonra başarı; koşulan sorguları tutar."""

    def __init__(self, hatalar):
        self.hatalar, self.sorgular = list(hatalar), []

    def execute(self, sorgu):
        self.sorgular.append(sorgu)
        if self.hatalar:
            raise self.hatalar.pop(0)
        hedef = sorgu.rsplit("TO '", 1)[1].split("'", 1)[0]
        pathlib.Path(hedef).touch()  # sahte COPY çıktısı


def test_suz_429da_geri_cekilir_var_olani_atlar_baska_hatada_durur(tmp_path, monkeypatch):
    uykular = []
    monkeypatch.setattr(kur, "uyu", uykular.append)
    monkeypatch.setattr(kur, "DOSYA_SAYISI", 2)
    (tmp_path / "1.parquet").touch()  # yarıda kalan koşu: var olan atlanır
    duck = SahteDuck([RuntimeError("HTTP 429 Too Many Requests")])
    kur.suz(duck, tmp_path, 50, RuntimeError)
    assert uykular == [kur.GERI_CEKILME, kur.BEKLEME] and len(duck.sorgular) == 2
    assert "stars >= 50" in duck.sorgular[0] and (tmp_path / "0.parquet").exists()
    (tmp_path / "0.parquet").unlink()
    with pytest.raises(RuntimeError):
        kur.suz(SahteDuck([RuntimeError("HTTP 403")]), tmp_path, 50, RuntimeError)


def test_ad_metni_ve_brew_eslemesi():
    assert (
        kur.ad_metni("nathan-hoche/RepoSniffer")
        == "nathan hoche RepoSniffer nathan hoche Repo Sniffer"
    )
    assert kur.brew_eslemesi([*BREW, ["x", "y", None, 0, "cask"]]) == {
        "tmux/tmux": "tmux Terminal multiplexer"
    }


def test_uzun_aciklama_github_siniriyla_kesilir():
    aday = kc.katalog_adayi(("o/r", "a" * 5000, None, "b" * 5000, 1, "", "", "", 0), 1)
    assert aday and len(aday["metin"]) <= 3 * 350


def test_komsu_konu_katalogda_tam_konu_yildiza_gore_yoksa_github(tmp_path, monkeypatch):
    yol = katalog_kur(tmp_path)
    assert adlar(kc.konu_ara("linux", None, yol)) == ["b/linux-notes", "a/sandbox-kit"]
    assert adlar(kc.konu_ara("sandbox", "go", yol)) == ["a/sandbox-kit"]  # dil süzgeci
    assert kc.konu_ara('linux" OR "x', None, yol) == []  # konu FTS5 işleci olamaz
    monkeypatch.setenv("LONCA_KATALOG", str(yol))
    monkeypatch.setattr(kc.kk, "komsu_ara", lambda s, k: pytest.fail("katalog varken GitHub"))
    assert adlar(kc.konu_tara("linux tool", "sandbox")) == ["a/sandbox-kit"]
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "yok.db"))
    monkeypatch.setattr(kc.kk, "komsu_ara", lambda s, k: [{"ad": "gh/x"}])
    assert adlar(kc.konu_tara("linux tool", "sandbox")) == ["gh/x"]


@pytest.mark.usefixtures("bos_ag")
def test_tara_komsu_konuyu_katalogdan_alir_bayat_olcuyle(monkeypatch, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(katalog_kur(tmp_path)))
    monkeypatch.setattr(ovm.kc.siralama, "komsu_konular", lambda *a: ["sandbox"])
    sonuc = ovm.tara("terminal multiplexer")
    komsu = next(a for a in sonuc["adaylar"] if a["ad"] == "a/sandbox-kit")
    assert komsu["kaynak"] == ["komşu (topic:sandbox)"] and komsu["yildiz"] == 900
    assert "ölçüler katalogdan (bayat)" in komsu["kalite"]


def test_cumle_ikilileri_birlikte_gecme_gucune_gore_katalog_yoksa_bos(tmp_path, monkeypatch):
    yol = katalog_kur(tmp_path)
    monkeypatch.setattr(kc, "IKILI_EN_AZ", 1)
    ikililer = kc.cumle_ikilileri(["linux", "sandbox", "process", "notes"], yol)
    assert ikililer[0] == ("sandbox", "process")  # ikisi de seyrek, hep birlikte: en güçlü
    assert ("sandbox", "notes") not in ikililer  # hiç birlikte geçmeyen çift yok
    assert kc.cumle_ikilileri(['x" OR "linux', "sandbox"], yol) == []  # terim işleç olamaz
    assert kc.cumle_ikilileri(["linux", "sandbox"], tmp_path / "yok.db") == []


@pytest.mark.usefixtures("bos_ag")
def test_tara_uzun_cumlede_guclu_ikiliyi_once_arar(monkeypatch, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(katalog_kur(tmp_path)))
    aranan = []

    def github(yol: str, parametre: dict | None = None, **_: object) -> str:
        if yol == "search/repositories":
            aranan.append((parametre or {})["q"])
        return '{"items": []}'

    monkeypatch.setattr(ovm.kk, "github", github)
    monkeypatch.setattr(kc, "cumle_ikilileri", lambda t: [("tls", "certificates")])
    ovm.tara("web server that sits in front of apps and gets tls certificates")
    assert "tls certificates" in aranan  # varyantlar eşzamanlı: sırası `test_siralama`'da
    aranan.clear()
    ovm.tara("terminal multiplexer")  # kısa sorguda güçlü çift aranmaz
    assert "tls certificates" not in aranan


def _ikili_katalog(dizin, birlikte):
    """`birlikte` depoda "alpha beta" birlikte, 20 depoda ayrı ayrı geçen katalog."""
    satirlar = [(i, f"o/b{i}", "alpha beta", None, 10, "mit", "Go", "2026", 0)
                for i in range(birlikte)]  # fmt: skip
    satirlar += [(100 + i, f"o/t{i}", ("alpha", "beta")[i % 2], None, 10, "mit", "Go", "2026", 0)
                 for i in range(20)]  # fmt: skip
    yol = dizin / f"k{birlikte}.db"
    kur.yaz(yol, satirlar, {}, {"kaynak": kc.ATIF})
    return yol


def test_seyrek_birlikte_gecen_cift_guclu_sayilmaz(tmp_path):
    """En az 10 depoda birlikte geçen çift güçlüdür; 9'da geçen seyrek (gürültü)."""
    assert kc.cumle_ikilileri(["alpha", "beta"], _ikili_katalog(tmp_path, 9)) == []
    assert kc.cumle_ikilileri(["alpha", "beta"], _ikili_katalog(tmp_path, 10)) == [
        ("alpha", "beta")
    ]


def test_other_lisansi_belirsiz_bicim_disi_ad_katalogu_sorgulamaz(monkeypatch):
    satir = ("o/a", "x", None, None, 10, "other", "Go", "2026-01-01", False)
    assert (kc.katalog_adayi(satir, 1) or {})["katalog"]["lisans"] == "NOASSERTION"
    monkeypatch.setattr(kc, "_oku", lambda *a: pytest.fail("biçim dışı ad sorguya gitti"))
    assert kc.ad_coz(["x;y", "a/b/c", "x'y"]) == []


def test_ad_cakismasinda_esit_ilgi_belirsizdir_aday_yapilmaz():
    """Aynı adlı iki depo ihtiyaçla eşit örtüşürse aday yok (yıldız ad çakışmasını çözmez; M23);
    örtüşmesi tek başına en yüksek olan seçilir."""
    kumeler = [{"template"}, {"generator"}]
    esit = [
        ("a/cog", "template generator", None, None),
        ("b/cog", "template generator", None, None),
    ]
    assert kc._ad_sec(esit, "cog", kumeler) == []
    ayrik = [esit[0], ("b/cog", "gear wheel", None, None)]
    assert kc._ad_sec(ayrik, "cog", kumeler) == [esit[0]]
