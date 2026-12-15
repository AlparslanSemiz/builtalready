"""Altın sette ölçüm kuralları (ağsız)."""

from omurga.kesif.kurallar import olcum, temel


def test_isabet_ilk_onda_harf_duyarsiz():
    adaylar = [temel.bos_aday(f"x/a{i}", "") for i in range(12)]
    assert olcum.isabet(adaylar, ["X/A3"]) == (4, adaylar[3])
    assert olcum.isabet(adaylar, ["x/a11"]) is None  # 12. sırada: ilk 10 dışında


def test_rapor_karari_yalniz_cekirdekten_uc_durum():
    a = temel.bos_aday("o/dogru", "")
    a["kaynak"] = ["github-arama"]
    bos = {"adaylar": [], "bakilan_kaynaklar": ["github-arama", "hn"], "taranamadi": {}}
    eksik = {**bos, "taranamadi": {"hn": "403"}}
    dolu = {**eksik, "adaylar": [a]}  # hn taranamadı ama cevap ilk 10'da: geçti
    cekirdek = {"metin": "q", "kabul": ["o/dogru"], "cekirdek": True}
    deneme = {**cekirdek, "metin": "d", "cekirdek": False}
    rapor, kod = olcum.olcum_raporu([(cekirdek, dolu), (deneme, bos)])
    assert kod == 0 and rapor.startswith("Karar: GEÇER")
    assert "ilk 10: 1/1 · ilk 3 (en iyi cevap): 1/1" in rapor
    assert (
        "| q | ✓ 1. o/dogru | 1. | github-arama | hn | hn |" in rapor and "| d | ✗ kaçtı |" in rapor
    )
    assert olcum.olcum_raporu([(cekirdek, eksik)])[1] == 2  # cevap yok, kaynak eksik
    rapor, kod = olcum.olcum_raporu([(cekirdek, eksik), (cekirdek | {"metin": "r"}, bos)])
    assert kod == 1 and "KALDI (geçmeyen: q; r)" in rapor


def test_model_ozeti_gercek_durumu_soyler():
    acik = olcum.model_ozeti
    dustu = {"model": "model yolu kullanılamadı: codex koşmadı"}
    assert acik([dustu, dustu, {"model": ""}], True).startswith("Model yolu: açık AMA HİÇ")
    karisik = acik([dustu, {"model": "model yolu (codex): sorgular a"}, {"model": ""}], True)
    assert karisik == "Model yolu: açık; 1 cümlede kullanıldı, 1 cümlede düştü (codex koşmadı)"
    assert acik([dustu], False) == "Model yolu: kapalı (--modelsiz)"


def _sonuc(adlar, taranamadi=None):
    adaylar = [temel.bos_aday(a, "") | {"kaynak": ["hn"]} for a in adlar]
    return {"adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": taranamadi or {}}


def test_ilk_on_ve_ilk_uc_sinirlari():
    adlar = [f"x/a{i}" for i in range(1, 13)]
    assert olcum.degerlendir({"metin": "q", "kabul": ["x/a10"]}, _sonuc(adlar))[0] == "gecti"
    assert olcum.degerlendir({"metin": "q", "kabul": ["x/a11"]}, _sonuc(adlar))[0] == "kacti"
    assert olcum.degerlendir({"metin": "q", "kabul": ["x/a3"]}, _sonuc(adlar))[1] is True
    assert olcum.degerlendir({"metin": "q", "kabul": ["x/a4"]}, _sonuc(adlar))[1] is False


def test_en_iyi_cevap_harf_duyarsiz_zenginlestirme_hatasi_olculemedi_degil():
    durum, ilk3, satir = olcum.degerlendir(
        {"metin": "q", "kabul": ["X/A2"]}, _sonuc(["x/a1", "x/a2"], {"repos/x/a1": "404"})
    )
    assert (durum, ilk3, satir[2], satir[3]) == ("gecti", True, "2.", "hn")
    yok = _sonuc(["x/a1"], {"repos/x/a1": "404"})
    assert olcum.degerlendir({"metin": "q", "kabul": ["o/b"]}, yok)[0] == "kacti"
    assert (
        olcum.degerlendir({"metin": "q", "kabul": ["o/b"]}, yok | {"taranamadi": {"hn": "x"}})[0]
        == "olculemedi"
    )


def test_en_iyi_cevap_kabulun_ilki_ilk_onda_baska_kabul_yeter():
    """İlk 3 yalnız en iyi cevaba (kabulün ilki) bakar (I-398); ilk 10 herhangi bir kabule."""
    sonuc = _sonuc(["o/diger", "x/a", "x/b", "o/en-iyi"])
    durum, ilk3, _ = olcum.degerlendir({"metin": "q", "kabul": ["o/en-iyi", "o/diger"]}, sonuc)
    assert (durum, ilk3) == ("gecti", False)


def test_cekirdek_bos_kaldi():
    deneme = {"metin": "d", "kabul": ["o/a"], "cekirdek": False}
    assert olcum.olcum_raporu([(deneme, _sonuc(["o/a"]))])[1] == 1
