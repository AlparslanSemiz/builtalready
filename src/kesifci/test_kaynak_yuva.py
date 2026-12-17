"""Kaynak dizininin ürüne katılması: yuva kipi (ilk 3 değişmez, canlı doğrulama, "N listede"),
komşular yalnız hakemli ya da derin koşuda; dosya yoksa ya da anahtar kapalıysa sonuç dizinsizle
aynı."""

import contextlib
import json
import threading

import pytest

from kesifci import kaynak_dizini as kd
from kesifci import kaynak_dizinle as dz
from kesifci import kaynak_kur as kur
from kesifci import kaynak_yuva as ky
from kesifci import kucuk
from kesifci import once_var_mi as ovm
from kesifci._dis import Taranamadi, ag
from kesifci.conftest import ORTAK, sahte_github
from kesifci.conftest import kaynak_satiri as _s
from kesifci.kaynak_okur import Satir
from kesifci.kurallar.temel import bos_aday


def _kucuk_dizin(tmp_path, satirlar):
    yol = tmp_path / "k.db"
    with contextlib.closing(kur.ac(yol)) as b:
        kd.yaz(b, "h", kd.Hub("h", "https://h", "k", ""), satirlar)
        dz.dizinle(b, tmp_path / "katalog-yok.db")
    return yol


def _sonuc(n):
    adaylar = [
        {"ad": f"o/a{i}", "link": f"https://github.com/o/a{i}", "kaynak": ["x"]} for i in range(n)
    ]
    return {"adaylar": adaylar, "taranamadi": {}, "bakilan_kaynaklar": []}


SIRALI = [  # "backup" sorgusunda bu sırayla gelir (terim sıklığı)
    _s("B", "d0", "https://github.com/o/d0", "backup backup backup backup"),
    _s("B", "d1", "https://github.com/o/d1", "backup backup backup"),
    _s("B", "w", "https://w.example/x", "backup backup"),
    _s("B", "d2", "https://github.com/o/d2", "backup tool"),
    _s("B", "d3", "https://github.com/o/d3", "backup tool for files"),
]


@pytest.mark.parametrize("uzunluk", [12, 5, 0])
def test_yuvaya_yalniz_dogrulanan_girer_ilk_uc_yerinde(monkeypatch, tmp_path, uzunluk):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(_kucuk_dizin(tmp_path, SIRALI)))
    cagri = sahte_github(monkeypatch, arsivli={"o/d0"}, yok={"o/d1"})
    sonuc = _sonuc(uzunluk)
    once = [a["ad"] for a in sonuc["adaylar"]]
    ky.ekle(sonuc, "backup")
    adlar = [a["ad"] for a in sonuc["adaylar"]]
    yer = min(uzunluk, kucuk.ILK - kucuk.KOTA["dizin"])
    assert adlar[:yer] == once[:yer] and adlar[yer + 2 :] == once[yer:]  # öndekiler yerinde
    assert adlar[yer : yer + 2] == ["o/d0", "o/d2"]  # d1 404: düştü, sıradaki GitHub adayı geldi
    assert cagri == ["o/d0", "o/d1", "o/d2"]  # yuvaya girecek kadar, en çok 3
    d0 = sonuc["adaylar"][yer]
    assert d0["arsiv"] and d0["yildiz"] == 10 and d0["ek_kanal"]
    assert sonuc["dogrulanmadi"] == [{"ad": "w.example/x/", "link": "https://w.example/x"}]
    assert sonuc["bulunamayan"] == ["o/d1"] and "kaynak-dizini" in sonuc["bakilan_kaynaklar"]


def test_dogrulanamayan_aday_yuvaya_girmez_listeyi_itmez(monkeypatch, tmp_path):
    satirlar = [*SIRALI, _s("B", "acik", "http://acik.example", "backup " * 6)]  # en önde, http
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(_kucuk_dizin(tmp_path, satirlar)))
    sahte_github(monkeypatch, hata={"o/d0"})  # kota ya da ağ: 502
    sonuc = _sonuc(12)
    ky.ekle(sonuc, "backup")
    assert [a["ad"] for a in sonuc["adaylar"]][8:11] == ["o/d1", "o/d2", "o/a8"]
    assert "repos/o/d0" in sonuc["taranamadi"]  # doğrulama notu sonuca
    assert sonuc["dogrulanmadi"] == [
        {"ad": "o/d0", "link": ""},  # bağlantı yalnız doğrulamanın döndürdüğü adresten
        {"ad": "w.example/x/", "link": "https://w.example/x"},
    ]
    sahte_github(monkeypatch, hata={"o/d0", "o/d1", "o/d2", "o/d3"})
    sonuc = _sonuc(12)
    ky.ekle(sonuc, "backup")
    assert sonuc["adaylar"] == _sonuc(12)["adaylar"] and len(sonuc["dogrulanmadi"]) == 3
    tablo = ovm.kt.tablo(sonuc | {"aranan": "backup", "kayitta": [], "model": ""}, [])
    assert "listeye girmedi): o/d0, o/d1, [w.example/x/](https://w.example/x)\n" in tablo


def test_yuva_kapali_ya_da_dosya_yoksa_hicbir_sey_yapmaz(monkeypatch, dizin, tmp_path):
    sahte_github(monkeypatch)
    for anahtar, dosya in (("0", dizin), ("", tmp_path / "yok.db")):
        monkeypatch.setenv("KESIF_KAYNAK_DIZINI", anahtar)
        monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dosya))
        sonuc = _sonuc(3)
        ky.ekle(sonuc, "backup")
        ky.komsu_ekle(sonuc)
        assert sonuc == _sonuc(3)


def test_yuva_dosya_bozuksa_not_duser_liste_ayni(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    kur.ac(dizin).close()  # FTS düştü: "kuruluyor"
    sonuc = _sonuc(3)
    ky.ekle(sonuc, "backup")
    assert sonuc["adaylar"] == _sonuc(3)["adaylar"] and "kaynak-dizini" in sonuc["uygulanamaz"]


def test_liste_sayisi_her_adaya(dizin):
    adaylar = [
        {"ad": "Restic/Restic", "link": "x"},
        {"ad": "borg", "link": "https://www.borgbackup.org/"},
        {"ad": "yok/yok", "link": "y"},
    ]
    kd.liste_sayilari(adaylar, dizin)
    assert [a.get("listede") for a in adaylar] == [2, 2, None]


def test_komsu_ekle_yalniz_dogrulanan_github_komsusu_havuza(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "restic/restic", "link": "https://github.com/restic/restic"}]
    ky.komsu_ekle(sonuc)
    assert sonuc["dizin_komsu"] == ["kopia/kopia"]  # borg GitHub dışı: komşu olmaz
    assert sonuc["adaylar"][-1]["kaynak"] == ["dizin komşusu: restic/restic"]
    assert sonuc["adaylar"][-1]["ek_kanal"]  # eksiklik kararında sayılmaz
    for kotu in ({"yok": {"kopia/kopia"}}, {"hata": {"kopia/kopia"}}):  # 404 ya da okunamadı
        sahte_github(monkeypatch, None, **kotu)
        sonuc["adaylar"] = sonuc["adaylar"][:1]
        ky.komsu_ekle(sonuc)
        assert sonuc["dizin_komsu"] == [] and len(sonuc["adaylar"]) == 1


def test_tara_dizini_yuvayla_katar_ilk_uc_ayni(monkeypatch, bos_ag, dizin, tmp_path):
    monkeypatch.setenv("KESIF_KATALOG", str(tmp_path / "katalog-yok.db"))
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)
    acik = ovm.tara("backup")
    assert "kaynak-dizini" in acik["bakilan_kaynaklar"]
    assert [a["ad"] for a in acik["adaylar"]] == ["restic/restic", "kopia/kopia"]
    assert acik["dogrulanmadi"] == [{"ad": "borgbackup.org", "link": "https://borgbackup.org"}]
    monkeypatch.setenv("KESIF_KAYNAK_DIZINI", "0")
    assert "kaynak-dizini" not in ovm.tara("backup")["bakilan_kaynaklar"]


def test_tara_komsulari_yalniz_hakemli_ya_da_derin_kosuda_ekler(monkeypatch, bos_ag):
    cagri = []
    monkeypatch.setattr(ovm.ky, "komsu_ekle", lambda s: cagri.append(s["aranan"]))
    monkeypatch.setattr(ovm.web, "ekle", lambda *_: None)
    ovm.tara("backup")
    assert cagri == []
    ovm.tara("backup", model=ovm.km.Hazir(derin=True))
    assert cagri == ["backup"]


def test_yuva_listedeki_adaya_liste_sayisi_yazar(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "restic/restic", "link": "https://github.com/restic/restic"}]
    ky.ekle(sonuc, "backup")
    assert sonuc["adaylar"][0]["listede"] == 2 and sonuc["adaylar"][0]["ad"] == "restic/restic"


def test_yuva_dolunca_baska_aday_dogrulanmaz(monkeypatch, tmp_path):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(_kucuk_dizin(tmp_path, SIRALI)))
    cagri = sahte_github(monkeypatch)
    sonuc = _sonuc(3)
    ky.ekle(sonuc, "backup")
    assert cagri == ["o/d0", "o/d1"] and len(sonuc["adaylar"]) == 5
    assert "dogrulanmadi" not in sonuc  # bakılan pencerede GitHub dışı yok


def test_dizin_isi_urunun_oteki_zenginlestirmesiyle_eszamanli(monkeypatch, dizin):
    """Dizinin doğrulaması ile `yaninda` (deps.dev puanı) aynı anda koşar: biri ötekini bekler."""
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    dizin_basladi, yan_basladi = threading.Event(), threading.Event()
    goruldu = []

    def oku(yol, *_, **__):
        dizin_basladi.set()
        goruldu.append(yan_basladi.wait(5))
        return json.dumps({"full_name": yol.removeprefix("repos/"), "stargazers_count": 1})

    def yan():
        yan_basladi.set()
        goruldu.append(dizin_basladi.wait(5))

    monkeypatch.setattr(ky.zg.kk, "gh_oku", oku)
    sonuc = _sonuc(3)
    ky.ekle(sonuc, "backup", yaninda=yan)
    assert goruldu and all(goruldu) and len(sonuc["adaylar"]) == 5


@pytest.mark.usefixtures("bos_ag")
def test_dizin_adayi_eksik_sonucu_tam_gostermez(monkeypatch, dizin, tmp_path, capsys):
    """Ürün aday bulamadı ve bir kaynak taranamadı: dizinin adayları listeyi doldursa da sonuç
    eksiktir (çıkış 3); karar dizinden önceki listeye göre."""
    monkeypatch.setenv("KESIF_KATALOG", str(tmp_path / "katalog-yok.db"))
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)

    def kapali(*_):
        raise Taranamadi("hn kapalı")

    monkeypatch.setattr(ovm.kk, "hn_ara", kapali)
    with pytest.raises(SystemExit) as cikis:
        ovm.main(["backup"])
    cikti = capsys.readouterr().out
    assert cikis.value.code == ovm.EKSIK_CIKIS and "restic/restic" in cikti
    assert cikti.startswith("SONUÇ EKSİK: hn taranamadı")


def test_yeniden_adlandirilan_depo_iki_kez_gorunmez_liste_sayisi_birlesir(monkeypatch, tmp_path):
    """Dizindeki eski ad (11ty/eleventy) doğrulamada yeni ada (11ty/buildawesome) döner: listedeki
    yeni adla aynı aday bir kez görünür; "N listede" iki adın listelerini birleştirir (h1 ile
    kopyası h2 tek, maden satırı sayılmaz)."""
    yol = tmp_path / "k.db"
    eski, yeni = "https://github.com/11ty/eleventy", "https://github.com/11ty/buildawesome"
    with contextlib.closing(kur.ac(yol)) as b:
        hublar = (("h1", eski, ORTAK), ("h2", eski, ORTAK), ("h3", yeni, []), ("x/stars", yeni, []))
        for hub, adres, ortak in hublar:  # x/stars: yıldız dökümü, sayılmaz
            satirlar = [
                *ortak,
                _s("SSG", "e", adres, "static site generator"),
                _s("SSG", "w", "https://w.example/x", "static site generator site"),
            ]
            kd.yaz(b, hub, kd.Hub(hub, "https://h", "k", ""), satirlar)  # fmt: skip
        maden = Satir("SSG", eski, "e", eski, "static site generator")
        kd.yaz(b, "h4", kd.Hub("h4", "https://h", "k", ""), [maden])
        dz.dizinle(b, tmp_path / "katalog-yok.db")
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(yol))
    sahte_github(monkeypatch, yeni_ad={"11ty/eleventy": "11ty/buildawesome"})
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "11ty/buildawesome", "link": yeni, "kaynak": []},
                        {"ad": "W", "link": "https://www.w.example/x/", "kaynak": []}]  # fmt: skip
    ky.ekle(sonuc, "static site generator")
    assert [a["ad"] for a in sonuc["adaylar"]] == ["11ty/buildawesome", "W"]
    assert sonuc["adaylar"][0]["listede"] == 2 and "dogrulanmadi" not in sonuc
    sonuc["adaylar"] = [{"ad": "o/onde", "link": "https://github.com/o/onde"}, *sonuc["adaylar"]]
    monkeypatch.setattr(ky.kd, "komsular", lambda *_: ["11ty/eleventy"])
    ky.komsu_ekle(sonuc)
    assert sonuc["dizin_komsu"] == [] and len(sonuc["adaylar"]) == 3


def test_iki_dizin_adayi_ayni_yeni_ada_donerse_bir_kez(monkeypatch, tmp_path):
    satirlar = [_s("B", "a", "https://github.com/o/eski", "backup backup"),
                _s("B", "b", "https://github.com/o/yeni", "backup")]  # fmt: skip
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(_kucuk_dizin(tmp_path, satirlar)))
    sahte_github(monkeypatch, yeni_ad={"o/eski": "o/yeni"})
    sonuc = _sonuc(0)
    ky.ekle(sonuc, "backup")
    assert [a["ad"] for a in sonuc["adaylar"]] == ["o/yeni"]


def test_yuva_ayiklamasi_buyuk_kucuk_harf_duyarsiz(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "Restic/Restic", "link": "https://github.com/Restic/Restic"}]
    ky.ekle(sonuc, "backup")
    assert [a["ad"].lower() for a in sonuc["adaylar"]].count("restic/restic") == 1


def test_komsu_ondeki_iki_adayin_en_cok_uc_komsusu(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)
    monkeypatch.setattr(
        ky.kd, "komsular", lambda arac: [f"{arac.split('/')[1]}/k{i}" for i in range(5)]
    )
    sonuc = _sonuc(3)
    ky.komsu_ekle(sonuc)
    assert sonuc["dizin_komsu"] == ["a0/k0", "a0/k1", "a0/k2", "a1/k0", "a1/k1", "a1/k2"]


def test_yanindaki_isin_hatasi_cagirana_gider(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    sahte_github(monkeypatch)

    def bozuk():
        raise ValueError("depsdev")

    with pytest.raises(ValueError, match="depsdev"):
        ky.ekle(_sonuc(3), "backup", yaninda=bozuk)


def test_dizin_kapaliyken_yanindaki_is_yine_kosar(monkeypatch, dizin):
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(dizin))
    monkeypatch.setenv("KESIF_KAYNAK_DIZINI", "0")
    kosan = []
    ky.ekle(_sonuc(3), "backup", kip="havuz", yaninda=lambda: kosan.append(1))
    assert kosan == [1]


def test_canli_dogrulama_sorgu_basina_en_cok_dort_ilk_tur_eszamanli(monkeypatch, tmp_path, taze):
    """Taze katalog (yuva 1) ve dizin (yuva 2) adayları hep okunamaz: ilk tur üç adayı aynı anda
    okur (biri ötekini bekler), toplam okuma `DOGRULANACAK`; liste itilmez."""
    pdf = [_s("P", f"d{i}", f"https://github.com/o/d{i}", "pdf " * (5 - i)) for i in range(4)]
    monkeypatch.setenv("KESIF_KAYNAK_DOSYA", str(_kucuk_dizin(tmp_path, [*ORTAK, *pdf])))
    engel, cagri = threading.Barrier(3, timeout=5), []

    def oku(yol, *_, **__):
        cagri.append(yol)
        if len(cagri) <= 3:
            engel.wait()  # sıralı okunsaydı BrokenBarrierError
        raise Taranamadi("gh", None, ag.Http(502))

    monkeypatch.setattr(ky.zg.kk, "gh_oku", oku)
    sonuc = _sonuc(12)
    ky.ekle(sonuc, "split pdf")
    assert len(cagri) == ky.DOGRULANACAK and sonuc["adaylar"] == _sonuc(12)["adaylar"]
    assert {"repos/o/d0", "repos/o/d1", f"repos/{taze[0]}"} == set(cagri[:3])


def test_liste_izi_yerelden_gelince_uzak_siteye_sorulmaz(dizin, monkeypatch):
    """Awesome sayısı yerel dizinden (17.12: uzaktaki tek istek 34 sn'ye çıkıyordu); dizin
    kapalıyken site yedek kalır."""
    sorulan = []
    monkeypatch.setattr(ky.zg, "_eco", lambda adres, tur=dict: sorulan.append(adres))
    monkeypatch.setattr(kd, "dizin_yolu", lambda: dizin)
    ad = "restic/restic"
    adaylar = [bos_aday(a, f"https://github.com/{a}") | {"yildiz": 5} for a in (ad, "o/yok")]
    ky.liste_izi(adaylar)
    ky.zg.ekosistem(adaylar, {})
    assert [a["awesome"] for a in adaylar] == [2, 0] and sorulan == []
    monkeypatch.setenv("KESIF_KAYNAK_DIZINI", "0")
    kapali = [bos_aday(ad, f"https://github.com/{ad}") | {"yildiz": 5}]
    ky.liste_izi(kapali)
    ky.zg.ekosistem(kapali, {})
    assert "awesome" not in kapali[0] and len(sorulan) == 1 and "awesome.ecosyste" in sorulan[0]
