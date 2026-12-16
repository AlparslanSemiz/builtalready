"""Kaynak dizininin ürüne katılması: yuva kipi (ilk 3 değişmez, canlı doğrulama, "N listede"),
komşular yalnız hakemli ya da derin koşuda; dosya yoksa ya da anahtar kapalıysa sonuç dizinsizle
aynı."""

import contextlib
import json
import threading

import pytest

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_kur as kur
from omurga.kesif import kaynak_yuva as ky
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Taranamadi, ag
from omurga.kesif.conftest import kaynak_satiri as _s


def _github(monkeypatch, *, arsivli=(), yok=(), hata=(), yeni_ad=None):
    """Sahte GitHub repo ucu: `yok` 404, `hata` 502, öteki depolar 10 yıldızla (`arsivli`
    arşivli; `yeni_ad` eski → yeni: taşınmış depo). Çağrılan depoları döner."""
    cagri = []

    def oku(yol, *_, **__):
        depo = yol.removeprefix("repos/")
        cagri.append(depo)
        if depo in yok or depo in hata:
            raise Taranamadi("gh", None, ag.Http(404 if depo in yok else 502))
        ad = (yeni_ad or {}).get(depo, depo)
        return json.dumps({"full_name": ad, "stargazers_count": 10, "archived": depo in arsivli})

    monkeypatch.setattr(ky.zg.kk, "gh_oku", oku)
    return cagri


def _kucuk_dizin(tmp_path, satirlar):
    yol = tmp_path / "k.db"
    with contextlib.closing(kur.ac(yol)) as b:
        kd.yaz(b, "h", kd.Hub("h", "https://h", "k", ""), satirlar)
        kur.dizinle(b, tmp_path / "katalog-yok.db")
    return yol


def _sonuc(n):
    adaylar = [
        {"ad": f"o/a{i}", "link": f"https://github.com/o/a{i}", "kaynak": ["x"]} for i in range(n)
    ]
    return {"adaylar": adaylar, "taranamadi": {}, "bakilan_kaynaklar": []}


@pytest.mark.parametrize("uzunluk", [12, 5, 0])
def test_yuva_ilk_ucu_degistirmez_son_yerlere_dogrulanmisi_koyar(monkeypatch, dizin, uzunluk):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch, arsivli={"restic/restic"}, yok={"kopia/kopia"})
    sonuc = _sonuc(uzunluk)
    once = [a["ad"] for a in sonuc["adaylar"]]
    ky.yuvala(sonuc, "backup")
    adlar = [a["ad"] for a in sonuc["adaylar"]]
    yer = min(uzunluk, ky.ILK - ky.YUVA)
    assert adlar[:yer] == once[:yer] and adlar[yer + 2 :] == once[yer:]  # öndekiler yerinde
    assert adlar[yer : yer + 2] == ["restic/restic", "borg"]  # kopia 404: düştü, sıradaki geldi
    restic, borg = sonuc["adaylar"][yer : yer + 2]
    assert restic["arsiv"] and restic["yildiz"] == 10 and "doğrulanmadı" not in restic["kaynak"]
    assert borg["kaynak"][-1] == "doğrulanmadı" and borg["listede"] == 2  # GitHub dışı
    assert sonuc["bulunamayan"] == ["kopia/kopia"] and "kaynak-dizini" in sonuc["bakilan_kaynaklar"]


def test_yuva_kapali_ya_da_dosya_yoksa_hicbir_sey_yapmaz(monkeypatch, dizin, tmp_path):
    _github(monkeypatch)
    for anahtar, dosya in (("0", dizin), ("", tmp_path / "yok.db")):
        monkeypatch.setenv("LONCA_KAYNAK_DIZINI", anahtar)
        monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dosya))
        sonuc = _sonuc(3)
        ky.yuvala(sonuc, "backup")
        ky.komsu_ekle(sonuc)
        assert sonuc == _sonuc(3)


def test_yuva_dosya_bozuksa_not_duser_liste_ayni(monkeypatch, dizin):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    kur.ac(dizin).close()  # FTS düştü: "kuruluyor"
    sonuc = _sonuc(3)
    ky.yuvala(sonuc, "backup")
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
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "restic/restic", "link": "https://github.com/restic/restic"}]
    ky.komsu_ekle(sonuc)
    assert sonuc["dizin_komsu"] == ["kopia/kopia"]  # borg GitHub dışı: komşu olmaz
    assert sonuc["adaylar"][-1]["kaynak"] == ["dizin komşusu: restic/restic"]
    assert sonuc["adaylar"][-1]["dizinden"]  # eksiklik kararında sayılmaz
    for kotu in ({"yok": {"kopia/kopia"}}, {"hata": {"kopia/kopia"}}):  # 404 ya da okunamadı
        _github(monkeypatch, **kotu)
        sonuc["adaylar"] = sonuc["adaylar"][:1]
        ky.komsu_ekle(sonuc)
        assert sonuc["dizin_komsu"] == [] and len(sonuc["adaylar"]) == 1


def test_tara_dizini_yuvayla_katar_ilk_uc_ayni(monkeypatch, bos_ag, dizin, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "katalog-yok.db"))
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)
    acik = ovm.tara("backup")
    assert "kaynak-dizini" in acik["bakilan_kaynaklar"]
    assert [a["ad"] for a in acik["adaylar"]][:2] == ["restic/restic", "borg"]
    monkeypatch.setenv("LONCA_KAYNAK_DIZINI", "0")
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
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "restic/restic", "link": "https://github.com/restic/restic"}]
    ky.yuvala(sonuc, "backup")
    assert sonuc["adaylar"][0]["listede"] == 2 and sonuc["adaylar"][0]["ad"] == "restic/restic"


def test_yuva_en_cok_uc_aday_dogrular(monkeypatch, tmp_path):
    satirlar = [_s("B", f"d{i}", f"https://github.com/o/d{i}", "backup") for i in range(6)]
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(_kucuk_dizin(tmp_path, satirlar)))
    cagri = _github(monkeypatch)
    sonuc = _sonuc(3)
    ky.yuvala(sonuc, "backup")
    assert len(cagri) == ky.DOGRULANACAK == 3 and len(sonuc["adaylar"]) == 5


def test_dizin_isi_urunun_oteki_zenginlestirmesiyle_eszamanli(monkeypatch, dizin):
    """Dizinin doğrulaması ile `yaninda` (deps.dev puanı) aynı anda koşar: biri ötekini bekler."""
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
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
    ky.ekle(sonuc, "backup", komsu=False, yaninda=yan)
    assert goruldu and all(goruldu) and len(sonuc["adaylar"]) == 5


@pytest.mark.usefixtures("bos_ag")
def test_dizin_adayi_eksik_sonucu_tam_gostermez(monkeypatch, dizin, tmp_path, capsys):
    """Ürün aday bulamadı ve bir kaynak taranamadı: dizinin adayları listeyi doldursa da sonuç
    eksiktir (çıkış 3); karar dizinden önceki listeye göre."""
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "katalog-yok.db"))
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)

    def kapali(*_):
        raise Taranamadi("hn kapalı")

    monkeypatch.setattr(ovm.kk, "hn_ara", kapali)
    with pytest.raises(SystemExit) as cikis:
        ovm.main(["backup"])
    cikti = capsys.readouterr().out
    assert cikis.value.code == ovm.EKSIK_CIKIS and "restic/restic" in cikti
    assert cikti.startswith("SONUÇ EKSİK: hn taranamadı")
