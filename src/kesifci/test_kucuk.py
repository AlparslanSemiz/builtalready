"""Küçük araç kanalı: yıldızsız sıra küçük ilgili aracı öne alır; yuva ilk 3'ü ve üst sırayı
değiştirmez, liste başına kotayı aşmaz; taze katalog üreticisi katalogdakini ve bozuk satırı atlar,
ağsız sahte parçalarla aranabilir dosya yazar."""

from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import kucuk
from omurga.kesif.kurallar.temel import bos_aday

KATALOG = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "dev/buyuk", "office suite: split and merge pdf files, mail, calendar and other things",
     None, 90000, "mit", "Go", "2026-01-01", 0),
    (2, "kisi/pdfkes", "split pdf pages", None, 60, "mit", "Go", "2026-01-01", 0),
    *((i, f"dolgu/d{i}", f"unrelated tool number {i}", None, 100, "mit", "Go", "2026", 0)
      for i in range(3, 12)),
]  # fmt: skip


def _aday(ad):
    return bos_aday(ad, f"https://github.com/{ad}") | {"kaynak": ["github-arama"]}


def test_yildizsiz_sira_kucuk_ilgili_araci_one_alir(tmp_path, monkeypatch):
    yol = tmp_path / "katalog.db"
    kur.yaz(yol, KATALOG, {}, {"kaynak": kc.ATIF})
    monkeypatch.setenv("LONCA_KATALOG", str(yol))
    yildizli = [a["ad"] for a in kc.katalog_ara([{"split"}, {"pdf"}], None, yol)]
    assert yildizli == ["dev/buyuk", "kisi/pdfkes"]  # log yıldız küçük aracı gömer
    ana, taze = kucuk.tara("split pdf")
    assert [a["ad"] for a in ana] == ["kisi/pdfkes", "dev/buyuk"] and taze == []  # taze dosya yok


def test_yuva_ilk_3_ve_ust_sirayi_korur_kotayi_asmaz():
    sirali = [_aday(f"s/{i}") for i in range(12)]
    ana = [_aday("s/1"), *(_aday(f"k/{i}") for i in range(5)), _aday("s/11")]
    taze = [_aday("k/0"), _aday("t/0"), _aday("t/1")]
    sonuc = [a["ad"] for a in kucuk.yuvala(sirali, [ana, taze])]
    assert sonuc[:6] == [f"s/{i}" for i in range(6)]
    assert sonuc[6:10] == ["k/0", "k/1", "k/2", "t/0"]  # ana 3, taze 1; ilk 10'daki s/1 atlanır
    assert sonuc[10:] == [f"s/{i}" for i in range(6, 12)]  # aşağı kayan sıra kaybolmaz
    assert kucuk.yuvala(sirali[:2], [ana, []])[:2] == sirali[:2]  # kısa listede de ilk sıra aynı


def test_yuva_asagidaki_zengin_satiri_tasir():
    sirali = [_aday(f"s/{i}") for i in range(12)]
    sirali[11]["yildiz"] = 77
    sonuc = kucuk.yuvala(sirali, [[_aday("s/11")], []])
    assert sonuc[9]["ad"] == "s/11" and sonuc[9]["yildiz"] == 77
    assert sonuc[9]["kaynak"] == ["github-arama", kucuk.ETIKET] and len(sonuc) == 12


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
    assert [a["ad"] for a in bulunan] == ["yeni/pdfkes"] and bulunan[0]["katalog"]["arsiv"]
