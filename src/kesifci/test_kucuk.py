"""Ek kanallar ve tek yuva kuralı: yıldızsız sıra küçük ilgili aracı öne alır; yuva ilk 3'ü ve üst
sırayı korur, kanal kotasını aşmaz, çok kanallı aday tek yer alıp öne geçer, boş kanalın yeri ana
listede kalır; hakem havuzuna kanal başına ilk 5, tavan aşılınca ek kanalların sonu kesilir; taze
katalogun yaşı tabloda, 90 günden eskiyse uyarı; taze üreticisi katalogdakini ve bozuk satırı
atlar, ağsız sahte parçalarla aranabilir dosya yazar."""

import gzip
from datetime import date
from typing import Any

import pytest

from omurga.kesif import hakem, kucuk
from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import kaynak_yuva as ky
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Taranamadi
from omurga.kesif.conftest import sahte_github
from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar.temel import bos_aday

KATALOG = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "dev/buyuk", "office suite: split and merge pdf files, mail, calendar and other things",
     None, 90000, "mit", "Go", "2026-01-01", 0),
    (2, "kisi/pdfkes", "split pdf pages", None, 60, "mit", "Go", "2026-01-01", 0),
    *((i, f"dolgu/d{i}", f"unrelated tool number {i}", None, 100, "mit", "Go", "2026", 0)
      for i in range(3, 12)),
]  # fmt: skip


def _aday(ad, kaynak="github-arama"):
    return bos_aday(ad, f"https://github.com/{ad}") | {"kaynak": [kaynak]}


def _adlar(adaylar):
    return [a["ad"] for a in adaylar]


def _sonuc(n):
    return {"adaylar": [_aday(f"s/{i}") for i in range(n)], "taranamadi": {},
            "bakilan_kaynaklar": []}  # fmt: skip


def test_yildizsiz_sira_kucuk_ilgili_araci_one_alir(tmp_path, monkeypatch):
    yol = tmp_path / "katalog.db"
    kur.yaz(yol, KATALOG, {}, {"kaynak": kc.ATIF})
    monkeypatch.setenv("LONCA_KATALOG", str(yol))
    assert _adlar(kc.katalog_ara([{"split"}, {"pdf"}], None, yol)) == ["dev/buyuk", "kisi/pdfkes"]
    cagri = sahte_github(monkeypatch)
    sonuc = _sonuc(12)
    ky.ekle(sonuc, "split pdf")  # ölçülen kota: katalog kanalına yuva yok
    assert sonuc == _sonuc(12) and cagri == []  # taze ve dizin de yok: liste aynı
    monkeypatch.setitem(kucuk.KOTA, "katalog", 2)
    ky.ekle(sonuc, "split pdf")
    assert _adlar(sonuc["adaylar"])[8:10] == ["kisi/pdfkes", "dev/buyuk"]  # canlı doğrulandı
    assert _adlar(sonuc["adaylar"])[:8] == [f"s/{i}" for i in range(8)]
    assert sonuc["adaylar"][8]["yildiz"] == 10 and "katalog" not in sonuc["adaylar"][8]


def test_taze_adayi_yuvaya_dogrulanip_girer_404_duser_arsiv_notu(monkeypatch, taze):
    cagri = sahte_github(monkeypatch, yok={taze[0]}, arsivli={taze[1]})
    sonuc = _sonuc(12)
    ky.ekle(sonuc, "split pdf")
    assert _adlar(sonuc["adaylar"]) == [*_adlar(_sonuc(9)["adaylar"]), taze[1], "s/9", "s/10",
                                        "s/11"]  # fmt: skip
    gelen = sonuc["adaylar"][9]
    assert gelen["yildiz"] == 10 and gelen["ek_kanal"] and "katalog" not in gelen
    assert gelen["kaynak"].count("ek kanal: taze") == 1  # ikinci turda etiket yinelenmez
    assert "arşivli" in siralama.kalite_notlari(gelen, date(2026, 12, 16))  # tabloda not
    assert cagri == taze[:2] and sonuc["bulunamayan"] == [taze[0]]  # 404 düştü, sıradaki geldi


def test_dogrulanamayan_taze_adayi_yuvaya_girmez_altta_gorunur(monkeypatch, taze):
    sahte_github(monkeypatch, hata=set(taze))  # ağ ya da kota: hiçbiri doğrulanamadı
    sonuc = _sonuc(12)
    ky.ekle(sonuc, "split pdf")
    assert sonuc["adaylar"] == _sonuc(12)["adaylar"]  # liste itilmedi
    assert sonuc["dogrulanmadi"] == [{"ad": a, "link": ""} for a in taze]
    tablo = kt.tablo(sonuc | {"aranan": "split pdf", "kayitta": [], "model": ""}, [])
    assert f"listeye girmedi): {', '.join(taze)}\n" in tablo


@pytest.mark.usefixtures("bos_ag")
def test_taze_adayi_eksik_sonucu_tam_gostermez_metni_kacisli(monkeypatch, taze, capsys):
    """Ana liste boş ve bir kaynak taranamadı: taze adayı listeye girse de sonuç eksik (çıkış 3);
    dış kaynağın açıklaması tabloda kaçışlı (bağlantı, HTML ya da hücre olamaz)."""
    sahte_github(monkeypatch)
    kotu = "[tik](javascript:x) | <b>"
    monkeypatch.setattr(kucuk, "_liste", lambda _s, yol: [
        a | {"aciklama": kotu} for a in kc.katalog_ara([{"pdf"}], None, yol, kc.YILDIZSIZ)
    ] if yol else [])  # fmt: skip

    def kapali(*_):
        raise Taranamadi("hn kapalı")

    monkeypatch.setattr(ovm.kk, "hn_ara", kapali)
    with pytest.raises(SystemExit) as cikis:
        ovm.main(["split pdf"])
    cikti = capsys.readouterr().out
    assert cikis.value.code == ovm.EKSIK_CIKIS and cikti.startswith("SONUÇ EKSİK: hn taranamadı")
    assert taze[0] in cikti and "\\[tik\\]\\(javascript:x\\) \\| \\<b\\>" in cikti


@pytest.mark.usefixtures("bos_ag")
@pytest.mark.parametrize("kip", [ovm.km.Hazir(), ovm.km.Hazir(derin=True)])
def test_kanal_dosyalari_yokken_sonuc_ek_kanalsizla_ayni(monkeypatch, kip):
    """Yıldızsız katalog, taze katalog, dizin ve gömme dosyası yok (conftest): `tara` ek kanal
    adımı hiç yokmuş gibi (main: yalnız deps.dev puanı) aynı sonucu verir; ek okuma yok."""
    cagri = sahte_github(monkeypatch)
    monkeypatch.setattr(ovm.web, "ekle", lambda *_: None)
    monkeypatch.setattr(ovm.kk, "github_ara", lambda *_: ([_aday("o/a"), _aday("o/b")], []))
    ek_kanalli, ilk = ovm.tara("split pdf", model=kip), len(cagri)
    monkeypatch.setattr(ovm.ky, "ekle", lambda _s, _q, _k, yan: yan and yan())
    assert ek_kanalli == ovm.tara("split pdf", model=kip)
    assert cagri[:ilk] == cagri[ilk:]  # ek canlı okuma yok


def test_tek_yuva_kurali_kota_cok_kanal_ve_bos_kanal():
    ust = {f"s/{i}" for i in range(10)}
    listeler = {
        "katalog": [_aday("s/1"), _aday("k/0"), _aday("ortak"), _aday("k/1"), _aday("k/2")],
        "taze": [],  # boş kanal: yeri ana listede kalır
        "dizin": [_aday("ortak"), _aday("d/0"), _aday("d/1")],
    }
    secilen = kucuk.sec(ust, listeler, {"katalog": 3, "taze": 1, "dizin": 2})
    assert _adlar(secilen) == ["ortak", "k/0", "k/1", "d/0", "d/1"]  # ortak tek yer, önde
    assert secilen[0]["kaynak"][-1] == "ek kanal: katalog, dizin"
    sirali = [_aday(f"s/{i}") for i in range(12)]
    sonuc = _adlar(kucuk.yerlestir(sirali, secilen))
    assert sonuc[:5] == [f"s/{i}" for i in range(5)] and sonuc[5:10] == _adlar(secilen)
    assert sonuc[10:] == [f"s/{i}" for i in range(5, 12)]  # aşağı kayan sıra kaybolmaz
    assert _adlar(kucuk.yerlestir(sirali, [])) == _adlar(sirali)  # kanal boşsa liste aynı
    assert _adlar(kucuk.yerlestir(sirali[:2], secilen[:1]))[:2] == ["s/0", "s/1"]  # kısa liste


def test_yuva_asagidaki_zengin_satiri_tasir():
    sirali = [_aday(f"s/{i}") for i in range(12)]
    sirali[11]["yildiz"] = 77
    yuva = kucuk.sec(set(), {"katalog": [_aday("s/11", "katalog")]}, {"katalog": 1})
    sonuc = kucuk.yerlestir(sirali, yuva)
    assert sonuc[9]["ad"] == "s/11" and sonuc[9]["yildiz"] == 77 and len(sonuc) == 12
    assert sonuc[9]["kaynak"] == ["github-arama", "ek kanal: katalog"]


def test_hakem_havuzu_kanal_basina_bes_tavanda_ek_kanal_kesilir(monkeypatch):
    ana = [_aday(f"s/{i}") for i in range(40)]
    listeler = {k: [_aday(f"{k}/{i}") for i in range(8)] for k in ("katalog", "taze", "dizin")}
    listeler["katalog"].insert(0, _aday("s/30"))  # ana listede havuz dışında: yeni satır açmaz
    monkeypatch.setattr(kucuk, "HAVUZ_AZAMI", 12)
    sonuc: dict[str, Any] = {"adaylar": list(ana)}
    kucuk.havuza(sonuc, listeler)
    beklenen = ["s/30", *(f"katalog/{i}" for i in range(4)), *(f"taze/{i}" for i in range(5))]
    assert sonuc["kanal_havuz"] == [*beklenen, "dizin/0", "dizin/1"]  # dizinin sonu kesildi
    assert _adlar(sonuc["adaylar"][:40]) == _adlar(ana) and len(sonuc["adaylar"]) == 40 + 11
    havuz = _adlar(a for _, a in kh.havuz(sonuc["adaylar"], sonuc["kanal_havuz"]))
    assert set(havuz) == set(_adlar(ana[: kh.HAVUZ])) | set(sonuc["kanal_havuz"])


def test_hakem_istemi_kanal_havuzunu_tasir(modelli, monkeypatch):
    monkeypatch.setattr(hakem, "readme_oku", lambda _: 0)
    sonuc = {"aranan": "split pdf", "amac": kam.birlestir({"is": "Split pdf."}, None),
             "adaylar": [_aday(f"s/{i}") for i in range(30)], "kanal_havuz": ["s/29"],
             "taranamadi": {}, "bakilan_kaynaklar": [], "uygulanamaz": {}}  # fmt: skip
    sorulan = []
    hakem.degerlendir(sonuc, lambda istem: sorulan.append(istem) or {"items": []})
    hepsi = "".join(sorulan)  # havuz parçalara bölünür
    assert '"name": "s/29"' in hepsi and '"name": "s/28"' not in hepsi


def test_taze_notu_yasi_gosterir_90_gunde_uyarir(tmp_path, monkeypatch):
    assert kucuk.taze_notu() == []  # dosya yok: satır yok
    yol = tmp_path / "taze.db"
    kur.yaz(yol, [], {}, {"tarih": "2026-12-01"})
    monkeypatch.setenv("LONCA_TAZE", str(yol))
    assert "(15 gün)" in kucuk.taze_notu(date(2026, 12, 16))[0]
    assert "90 günden eski" in kucuk.taze_notu(date(2027, 3, 2))[0]


def test_taze_satirlari_katalogdakini_ve_bozugu_atlar():
    metin = "\n".join([
        "yeni/arac\tsplit pdf pages\tpdf\t12\tmit\tGo\t2026-11-01\t0\t2026-11-19 09:00:00",
        "Eski/Arac\tvar\t\t500\t\tGo\t2026-01-01\t0\t2026-11-18 01:00:00",  # katalogda (büyük harf)
        "bozuk/satir\teksik alan",
        "yildiz/yok\tx\t\t?\t\t\t2026-01-01\t0\t2026-11-20 00:00:00",
    ])  # fmt: skip
    meta = {}
    satirlar = list(kur.taze_satirlari(metin, {"eski/arac"}, meta))
    assert satirlar == [
        ("yeni/arac", "split pdf pages", "pdf", 12, "mit", "Go", "2026-11-01", False)
    ]
    assert meta == {"son_goruntu": "2026-11-19 09:00:00"}


def test_taze_kur_agsiz_parcalardan_aranabilir_dosya_yazar(tmp_path, monkeypatch):
    satir = "yeni/pdfkes\tsplit pdf pages\tpdf\t12\tmit\tGo\t2026-11-01\t1\t2026-11-19 09:00:00"
    monkeypatch.setattr(kur, "_taze_parca", lambda parca, _esik: satir if parca == 0 else "")
    cikis = tmp_path / "taze.db"
    kur.taze(["--cikis", str(cikis)])
    bulunan = kc.katalog_ara([{"pdf"}], None, cikis, kc.YILDIZSIZ)
    assert _adlar(bulunan) == ["yeni/pdfkes"] and bulunan[0]["katalog"]["arsiv"]
    assert kc.meta(cikis)["son_goruntu"] == "2026-11-19 09:00:00"


def test_taze_parca_gzip_acar_sinirli(monkeypatch):
    """Gövde gzip'se açılır; açık boyut `TAZE_ACIK`'ı geçerse (bomba) okunmuş sayılmaz."""
    govde = gzip.compress(b"a/b\tkisa\n" * 100)
    monkeypatch.setattr(kur, "getir_bayt", lambda *_: govde)
    assert kur._taze_parca(0, 10).startswith("a/b\tkisa")
    monkeypatch.setattr(kur, "TAZE_ACIK", 50)
    with pytest.raises(Taranamadi, match="geçiyor"):
        kur._taze_parca(0, 10)
