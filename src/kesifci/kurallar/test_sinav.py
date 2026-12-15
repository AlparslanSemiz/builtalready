"""Kalıcı sınavın saf kuralları (ağsız): iki dosya biçimi aynı soruya iner; biçim dışı dosyanın
iletisi sorgu metni taşımaz; özet önceki koşuyla farkı yazar."""

import pytest

from omurga.kesif.kurallar import sinav


def test_ihtiyac_ve_altin_bicimi_ayni_sorulara_iner():
    ihtiyac = {"ihtiyac": [{"kisa": "k1", "cumle": "c1", "kabul": ["o/a"], "zorluk": "zor"}]}
    altin = {
        "sorgu": [
            {"metin": "k1", "tur": "kisa", "kabul": ["o/a"], "cekirdek": False},
            {"metin": "c1", "tur": "cumle", "kabul": ["o/a"], "cekirdek": False},
            {"metin": "k2", "tur": "kisa", "kabul": ["o/a"], "cekirdek": False},  # yeni soru
        ]
    }
    beklenen = {"no": 1, "kabul": ["o/a"], "kisa": "k1", "cumle": "c1"}
    assert sinav.sorular(ihtiyac) == [beklenen | {"zorluk": "zor"}]
    ikisi = sinav.sorular(altin)
    assert ikisi[0] == beklenen | {"zorluk": None}
    assert ikisi[1] == {"no": 2, "kabul": ["o/a"], "zorluk": None, "kisa": "k2", "cumle": None}


@pytest.mark.parametrize(
    "veri",
    [
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": []}]},
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": "o/a"}]},
        {"ihtiyac": [{"kabul": ["o/a"], "zorluk": "GIZLI SORGU"}]},
        {"sorgu": [{"metin": "GIZLI SORGU", "tur": "uzun", "kabul": ["o/a"]}]},
        {"a": [{"kisa": "x", "kabul": ["o/a"]}], "b": [{"kisa": "y", "kabul": ["o/a"]}]},
    ],
)
def test_bicim_disi_dosya_reddedilir_ileti_metin_tasimaz(veri):
    with pytest.raises(ValueError, match=r"^(soru|satır) \d|tek bir soru") as hata:
        sinav.sorular(veri)
    assert "GIZLI" not in str(hata.value)


def test_ozet_onceki_kosuyla_farki_yazar_eksik_kayitta_fark_yok():
    simdi = {"kisa-kapali": {"n": 4, "ilk10": 3, "ilk3": 2, "olculemedi": 0}}
    once = {"kisa-kapali": {"n": 4, "ilk10": 2, "ilk3": 2, "olculemedi": "bozuk"}}
    tablo = sinav.ozet_tablosu(simdi, once)
    assert "| kisa-kapali | 3/4 (+1) | 2/4 (=) | 0 |" in tablo
    assert "| kisa-kapali | 3/4 | 2/4 | 0 |" in sinav.ozet_tablosu(simdi, None)
