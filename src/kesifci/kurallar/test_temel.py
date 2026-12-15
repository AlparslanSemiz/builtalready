"""Aday satırı kuralları (saf): awesome listesinde başlık araması, aday birleştirme, paket özeti."""

from omurga.kesif.kurallar import temel


def _satir(baslik, aciklama="", link="https://x.dev"):
    return f"- [{baslik}]({link}) - {aciklama}"


def test_liste_ara_basliksiz_rozetli_esigi_gecmeyen_satiri_almaz_tavanda_durur():
    yedi = "\n".join(_satir(f"secret scanner {i}") for i in range(7))
    assert len(temel.liste_ara(yedi, "secret scanner")) == 6
    readme = "\n".join([
        _satir("Other tool", "a secret scanner"),  # terim yalnız açıklamada
        _satir("!secret scanner badge"),  # rozet
        _satir("secret helper"),  # üç terimde tek terim: eşik iki
        _satir("secret scanner tool"),
    ])  # fmt: skip
    adlar = [a["ad"] for a in temel.liste_ara(readme, "secret scanner rotation")]
    assert adlar == ["secret scanner tool"]


def test_ekle_bilinmeyen_none_degeri_yeni_degerle_dolar():
    adaylar = {}
    temel.ekle(adaylar, [temel.bos_aday("o/a", "") | {"indirme_ay": None}], "npm")
    temel.ekle(adaylar, [temel.bos_aday("o/a", "") | {"indirme_ay": 900}], "crates")
    assert adaylar["o/a"]["indirme_ay"] == 900 and adaylar["o/a"]["kaynak"] == ["npm", "crates"]


def test_paket_ozeti_en_yeni_surum_crate_aylik_indirme():
    paketler = [{"latest_release_published_at": t} for t in ("2026-01-05T00", "2026-11-02T00")]
    assert temel.paket_ozeti(paketler)["son_surum"] == "2026-11-02"
    crate = temel.crate_adayi({"name": "x", "recent_downloads": 30}, lambda _adres: None)
    assert crate["indirme_ay"] == 10


def test_temizle_denetim_ve_bicim_karakterini_atar_veri_icinde_de():
    """C0, C1 (CSI U+009B) ve Unicode biçim karakterleri (sıfır genişlik, yön değiştirme, yalıtma,
    BOM) atılır; satır sonu boşluk olur; JSON verisinde anahtar ve iç içe metin de temizlenir."""
    kotu = "a\x1b[2J\x9b2J\u200bb\u202ec\u2066d\ufeff\ne"
    assert temel.temizle(kotu) == "a[2J2Jbcd e"
    veri = temel.temiz_veri({"k\u200f": [kotu, 3, None, ("x\x9b",)], "n": True})
    assert veri == {"k": ["a[2J2Jbcd e", 3, None, ["x"]], "n": True}
