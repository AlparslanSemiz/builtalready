"""Aday satırı kuralları (saf): awesome listesinde başlık araması, aday birleştirme, paket özeti,
çıktı süzgeci."""

import sys
import unicodedata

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


def test_temizle_her_cc_ve_cf_karakterini_atar_bagimsiz_unicode_taramasi():
    """Bağımsız kâhin: bütün Unicode'da `unicodedata` kategorisi Cc ya da Cf olan her karakter
    (U+061C, U+2060-2064, U+00AD dahil; X12) iki rakam arasında atılır; sekme ve satır sonu
    boşluk olur. Süzgecin kendi kuralına bakılmaz."""
    bosluk = {"\t", "\n", "\r"}
    kalan = [
        f"U+{kod:04X}"
        for kod in range(sys.maxunicode + 1)
        if unicodedata.category(k := chr(kod)) in {"Cc", "Cf"}
        and temel.temizle(f"1{k}2") != ("1 2" if k in bosluk else "12")
    ]
    assert kalan == []


def test_birlestirici_yalniz_harf_ve_emoji_arasinda_kalir():
    """ZWJ ve ZWNJ iki yanında harf, işaret ya da emoji varsa kalır (aile emojisi, Farsça yazım);
    öteki yerde atılır (yanı denetim ya da biçim karakteri ise de)."""
    aile, farsca = "\U0001f468\u200d\U0001f469\u200d\U0001f467", "\u0645\u06cc\u200c\u062e\u0648"
    assert temel.temizle(aile) == aile and temel.temizle(farsca) == farsca
    assert temel.temizle("\u2764\ufe0f\u200d\U0001f525") == "\u2764\ufe0f\u200d\U0001f525"
    tenli = "\U0001f469\U0001f3fd\u200d\U0001f4bb"  # ten rengi (Sk) + ZWJ
    assert temel.temizle(tenli) == tenli
    for kotu in ("\u200da", "a\u200d", "a\u200d\u202eb", "1\u200c2", "a\u200d\u200db"):
        assert "\u200c" not in temel.temizle(kotu) and "\u200d" not in temel.temizle(kotu)
