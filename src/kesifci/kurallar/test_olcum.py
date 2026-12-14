"""Keşif hattının saf kuralları ve altın sorgu seti (ağsız)."""

from omurga.kurallar import kesif


def test_isabet_ilk_onda_harf_duyarsiz():
    adaylar = [kesif.bos_aday(f"x/a{i}", "") for i in range(12)]
    assert kesif.isabet(adaylar, ["X/A3"]) == (4, adaylar[3])
    assert kesif.isabet(adaylar, ["x/a11"]) is None  # 12. sırada: ilk 10 dışında


def test_rapor_gecer_karari_yalniz_cekirdekten():
    a = kesif.bos_aday("o/dogru", "")
    a["kaynak"] = ["github-arama"]
    bos = {"adaylar": [], "bakilan_kaynaklar": ["github-arama", "hn"], "taranamadi": {"hn": "403"}}
    dolu = {**bos, "adaylar": [a]}
    cekirdek = {"metin": "q", "kabul": ["o/dogru"], "cekirdek": True}
    deneme = {**cekirdek, "cekirdek": False}
    rapor, gecti = kesif.olcum_raporu([(cekirdek, dolu), (deneme, bos)])
    assert gecti and rapor.startswith("Karar: GEÇER")
    assert "| q | ✓ 1. o/dogru | github-arama | hn | hn |" in rapor
    rapor, gecti = kesif.olcum_raporu([(cekirdek, bos)])
    assert not gecti and "KALDI (kaçan: q)" in rapor
