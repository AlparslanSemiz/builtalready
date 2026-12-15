"""Altın sette ölçüm kuralları (ağsız)."""

from omurga.kurallar import kesif, kesif_olcum


def test_isabet_ilk_onda_harf_duyarsiz():
    adaylar = [kesif.bos_aday(f"x/a{i}", "") for i in range(12)]
    assert kesif_olcum.isabet(adaylar, ["X/A3"]) == (4, adaylar[3])
    assert kesif_olcum.isabet(adaylar, ["x/a11"]) is None  # 12. sırada: ilk 10 dışında


def test_rapor_karari_yalniz_cekirdekten_uc_durum():
    a = kesif.bos_aday("o/dogru", "")
    a["kaynak"] = ["github-arama"]
    bos = {"adaylar": [], "bakilan_kaynaklar": ["github-arama", "hn"], "taranamadi": {}}
    eksik = {**bos, "taranamadi": {"hn": "403"}}
    dolu = {**eksik, "adaylar": [a]}  # hn taranamadı ama cevap ilk 10'da: geçti
    cekirdek = {"metin": "q", "kabul": ["o/dogru"], "cekirdek": True}
    deneme = {**cekirdek, "metin": "d", "cekirdek": False}
    rapor, kod = kesif_olcum.olcum_raporu([(cekirdek, dolu), (deneme, bos)])
    assert kod == 0 and rapor.startswith("Karar: GEÇER")
    assert "ilk 10: 1/1 · ilk 3 (en iyi cevap): 1/1" in rapor
    assert (
        "| q | ✓ 1. o/dogru | 1. | github-arama | hn | hn |" in rapor and "| d | ✗ kaçtı |" in rapor
    )
    assert kesif_olcum.olcum_raporu([(cekirdek, eksik)])[1] == 2  # cevap yok, kaynak eksik
    rapor, kod = kesif_olcum.olcum_raporu([(cekirdek, eksik), (cekirdek | {"metin": "r"}, bos)])
    assert kod == 1 and "KALDI (geçmeyen: q; r)" in rapor


def test_model_ozeti_gercek_durumu_soyler():
    acik = kesif_olcum.model_ozeti
    dustu = {"model": "model yolu kullanılamadı: codex koşmadı"}
    assert acik([dustu, dustu, {"model": ""}], True).startswith("Model yolu: açık AMA HİÇ")
    karisik = acik([dustu, {"model": "model yolu (codex): sorgular a"}, {"model": ""}], True)
    assert karisik == "Model yolu: açık; 1 cümlede kullanıldı, 1 cümlede düştü (codex koşmadı)"
    assert acik([dustu], False) == "Model yolu: kapalı (--modelsiz)"
