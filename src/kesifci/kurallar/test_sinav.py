"""Kalıcı sınavın saf kuralları (ağsız): iki dosya biçimi aynı soruya iner; "yok" sorusu ve katman;
biçim dışı ya da boş dosyanın iletisi sorgu metni taşımaz; ölçülemeyen paydadan çıkar; deney
koşulları eşleşmeyen koşu karşılaştırılmaz."""

import pytest

from omurga.kesif.kurallar import sinav, tablo, temel


def test_ihtiyac_ve_altin_bicimi_ayni_sorulara_iner():
    ihtiyac = {"ihtiyac": [{"kisa": "k1", "cumle": "c1", "kabul": ["o/a"], "zorluk": "zor"}]}
    altin = {
        "sorgu": [
            {"metin": "k1", "tur": "kisa", "kabul": ["o/a"], "cekirdek": False},
            {"metin": "c1", "tur": "cumle", "kabul": ["o/a"], "cekirdek": False},
            {"metin": "k2", "tur": "kisa", "kabul": ["o/a"], "cekirdek": False},  # yeni soru
        ]
    }
    beklenen = {
        "no": 1,
        "kabul": ["o/a"],
        "katman": None,
        "yok": False,
        "kisa": "k1",
        "cumle": "c1",
    }
    assert sinav.sorular(ihtiyac) == [beklenen | {"zorluk": "zor"}]
    ikisi = sinav.sorular(altin)
    assert ikisi[0] == beklenen | {"zorluk": None}
    assert ikisi[1] == beklenen | {"no": 2, "zorluk": None, "kisa": "k2", "cumle": None}


def test_yok_sorusu_ve_katman():
    veri = {"ihtiyac": [{"cumle": "c", "kabul": [], "beklenen": "yok", "katman": "500-alti"}]}
    (soru,) = sinav.sorular(veri)
    assert soru["yok"] is True and soru["katman"] == "500-alti" and soru["kabul"] == []


@pytest.mark.parametrize(
    "veri",
    [
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": []}]},
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": ["o/a"], "beklenen": "yok"}]},
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": [], "beklenen": "GIZLI"}]},
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": "o/a"}]},
        {"ihtiyac": [{"kabul": ["o/a"], "zorluk": "GIZLI SORGU"}]},
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": ["o/a"], "zorluk": [1]}]},
        {"ihtiyac": [{"kisa": "GIZLI SORGU", "kabul": ["o/a"], "katman": {"a": 1}}]},
        {"sorgu": [{"metin": "GIZLI SORGU", "tur": "uzun", "kabul": ["o/a"]}]},
        {"a": [{"kisa": "x", "kabul": ["o/a"]}], "b": [{"kisa": "y", "kabul": ["o/a"]}]},
        {"sorgu": []},
    ],
)
def test_bicim_disi_ya_da_bos_dosya_reddedilir_ileti_metin_tasimaz(veri):
    with pytest.raises(ValueError, match=r"^(soru|satır) \d|tek bir soru|soru yok") as hata:
        sinav.sorular(veri)
    assert "GIZLI" not in str(hata.value)


def _sonuc(adlar, taranamadi=None):
    adaylar = [temel.bos_aday(a, "") | {"kaynak": ["hn"]} for a in adlar]
    return {"adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": taranamadi or {}}


def _soru(no, kabul, yok=False):
    return {"no": no, "kabul": kabul, "zorluk": None, "katman": None, "yok": yok, "kisa": "q",
            "cumle": None}  # fmt: skip


def test_sayilar_olculemeyen_paydadan_cikar_ilk3_en_iyi_cevap_mrr_yok_ayri():
    kip = "kisa-kapali"
    olcumler = [
        sinav.olcum(_soru(1, ["o/a"]), kip, _sonuc(["o/a"])),  # 1. sıra
        sinav.olcum(_soru(2, ["o/en-iyi", "o/b"]), kip, _sonuc(["o/b", "x/1", "x/2", "o/en-iyi"])),
        sinav.olcum(_soru(3, ["o/c"]), kip, _sonuc([], {"hn": "403"})),  # ölçülemedi
        sinav.olcum(_soru(4, ["o/d"]), kip, _sonuc(["x/1"])),  # kaçtı
        sinav.olcum(_soru(5, [], yok=True), kip, _sonuc(["x/1", "x/2", "x/3", "x/4"])),
    ]
    s = sinav.sayilar(olcumler, [kip])[kip]
    assert (s["n"], s["olculemedi"], s["ilk10"], s["ilk3"]) == (4, 1, 2, 1)
    assert s["mrr"] == pytest.approx((1 + 1) / 3, abs=1e-4)  # 1/1 + 1/1, payda 4 − 1
    assert s["yok"] == {"n": 1, "gosterilen": 3, "olculemedi": 0}
    isabet = sinav.isabetler(olcumler)[kip]
    assert isabet == {"ilk10": [1, 2], "ilk3": [1], "olculemedi": [3]}


def _kayit(**kosul):
    return {"kosullar": {"model": True, "kol": None, "katalog": "yok"} | kosul,
            "model": {"acik": True, "kullanildi": 1, "dustu": 0}}  # fmt: skip


def test_karsilastirma_kosul_farkinda_yok_model_farkinda_model_kollari_duser():
    simdi = _kayit()
    once = _kayit() | {"tarih": "t", "commit": "c", "sayilar": {"kisa-kapali": {}, "cumle-acik": {},
                                                                 "cumle-ad": {}}}  # fmt: skip
    assert sinav.karsilastirma(simdi, None) == (None, "Fark: bu sınavın önceki koşusu yok")
    parca, notu = sinav.karsilastirma(simdi, once | {"kosullar": _kayit(kol="oyun")["kosullar"]})
    assert parca is None and "(kol): karşılaştırılamaz" in notu
    assert sinav.karsilastirma(simdi, {"sayilar": {}})[0] is None  # eski kayıt: koşul yok
    parca, notu = sinav.karsilastirma(simdi, once | {"model": {"acik": True, "kullanildi": 0}})
    assert set((parca or {})["sayilar"]) == {"kisa-kapali"} and "model açık kollar" in notu
    ayni = sinav.karsilastirma(simdi, once)[0] or {}
    assert set(ayni["sayilar"]) == {"kisa-kapali", "cumle-acik", "cumle-ad"}


def test_esli_yalniz_iki_kosu_da_tam_olculduyse():
    simdi = {"ilk10": [1, 2, 3], "ilk3": [1], "olculemedi": []}
    assert sinav.esli(simdi, {"ilk10": [2, 4], "ilk3": [], "olculemedi": []}, "ilk10") == (1, 2)
    assert sinav.esli(simdi, {"ilk10": [2], "ilk3": [], "olculemedi": [5]}, "ilk10") is None
    assert sinav.esli(simdi | {"olculemedi": [5]}, simdi, "ilk3") is None
    assert sinav.esli(simdi, None, "ilk3") is None


def _tek_sonuc(model="", taranamadi=None):
    return {"adaylar": [temel.bos_aday("o/a", "")], "taranamadi": taranamadi or {},
            "bakilan_kaynaklar": ["hn"], "model": model}  # fmt: skip


def test_olculebilirlik_isabetten_bagimsiz_model_dusmesi_model_kolunda_olculemez():
    """Kaynak kesintisi olan soru isabet etse de ölçülemez (C5: eskiden yalnız kaçıran soru
    paydadan düşüyordu); model düşen soru model açık kollarda ölçülemez (C7), kapalı kolda
    ölçülür; oran ve MRR aynı tam ölçülmüş kümede."""
    (soru,) = sinav.sorular({"ihtiyac": [{"kisa": "k", "cumle": "c", "kabul": ["o/a"]}]})
    kesik = sinav.olcum(soru, "kisa-kapali", _tek_sonuc(taranamadi={"github-arama": "HTTP 503"}))
    assert (kesik["durum"], kesik["ilk3"], kesik["sira"]) == ("olculemedi", False, None)
    dustu = _tek_sonuc("model yolu kullanılamadı: codex 1")
    for kip in ("cumle-acik", "cumle-ad", "cumle-sorgu"):
        assert sinav.olcum(soru, kip, dustu)["durum"] == "olculemedi", kip
    assert sinav.olcum(soru, "cumle-kapali", dustu)["durum"] == "gecti"
    tam = sinav.olcum(soru | {"no": 2}, "kisa-kapali", _tek_sonuc())
    sayi = sinav.sayilar([kesik, tam], ["kisa-kapali"])["kisa-kapali"]
    assert (sayi["olculemedi"], sayi["ilk10"], sayi["ilk3"], sayi["mrr"]) == (1, 1, 1, 1.0)
    assert sinav.isabetler([kesik, tam])["kisa-kapali"]["ilk3"] == [2]


KAYNAK_NOTLARI = ("model-sorgu (http/2 client)", "github-arama (1 varyant)", "hn", "deps.dev")
ADAY_NOTLARI = ("repos/o/a", "repos/o/a/readme", "ecosyste.ms/o/a", "deps.dev/o/a", "brew/önbellek")


@pytest.mark.parametrize("not_", KAYNAK_NOTLARI + ADAY_NOTLARI + ("ihtiyaç-metni/dosya",))
def test_sinav_ve_tablo_ayni_eksik_kuralini_paylasir(not_):
    """Not türü anahtarın parantez öncesi adından: model sorgusunun metnindeki "/" kaynak notunu
    aday notu yapmaz (X9); tablo (aday yokken) ile sınav aynı notu eksik sayar."""
    (soru,) = sinav.sorular({"ihtiyac": [{"kisa": "k", "cumle": "c", "kabul": ["o/a"]}]})
    s = _tek_sonuc(taranamadi={not_: "HTTP 502"})
    olculemez = sinav.olcum(soru, "kisa-kapali", s)["durum"] == "olculemedi"
    assert olculemez == bool(tablo.eksik_nedenleri(s | {"adaylar": []})) == (not_ in KAYNAK_NOTLARI)


def test_model_dusen_soru_kimlikleri_farkliysa_model_kollari_karsilastirilmaz():
    """Düşme sayısı eşit, düşen sorular farklı: model açık kollar eşli karşılaştırılmaz (C7)."""
    kosul = dict.fromkeys(sinav.KOSUL)
    once = {"kosullar": kosul, "sayilar": {"cumle-acik": {}, "cumle-kapali": {}}, "isabet": {},
            "model": {"acik": True, "kullanildi": 1, "dustu": 1, "dusen_sorular": [1]}}  # fmt: skip
    simdi = once | {"model": once["model"] | {"dusen_sorular": [2]}}
    parca, notu = sinav.karsilastirma(simdi, once)
    assert parca is not None and "karşılaştırılamaz" in notu
    assert list(parca["sayilar"]) == ["cumle-kapali"]


def test_oneri_ailesi_kosula_farkli_aileyle_karsilastirilmaz_eski_kayit_codex_sayilir():
    assert sinav.aile_kosulu({"codex": 20}) == {} and sinav.aile_kosulu({}) == {}
    assert sinav.aile_kosulu({"codex": 18, "claude": 2}) == {"oneri_aile": "claude+codex"}
    assert sinav.aile_kosulu({"claude": 3, "codex": 0}) == {"oneri_aile": "claude"}
    once = _kayit() | {"tarih": "t", "commit": "c", "sayilar": {"cumle-acik": {}}}  # eski kayıt
    assert sinav.karsilastirma(_kayit(), once)[0] is not None  # yalnız Codex: karşılaştırılır
    parca, notu = sinav.karsilastirma(_kayit(oneri_aile="claude"), once)
    assert parca is None and "(oneri_aile): karşılaştırılamaz" in notu
    assert (
        sinav.aile_kirilimi({"aile": {"codex": 18, "claude": 2}}) == " · aile: claude 2, codex 18"
    )
    assert sinav.aile_kirilimi({}) == ""
