"""Keşifçi tablosu (saf): varsayılan ilk 15 aday, kısaltılmış açıklama, GitHub'da olmayan depo
bağlantısı yalnız sayıyla."""

import json
import unicodedata

from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar.temel import OLCULER, bos_aday, paket_ozeti


def sonuc(n, taranamadi=None):
    adaylar = [bos_aday(f"o/a{i}", f"https://github.com/o/a{i}") for i in range(n)]
    adaylar[0]["aciklama"] = "Fast | async link checker\nwritten in Rust " + "x" * 80
    return {"aranan": "q", "kayitta": [], "adaylar": adaylar, "bakilan_kaynaklar": ["hn"],
            "taranamadi": taranamadi or {}, "komsu": [], "model": ""}  # fmt: skip


def test_varsayilan_ilk_15_hepsi_bayragiyla_tamami():
    metin = kt.tablo(sonuc(20), [])
    assert "[o/a14]" in metin and "[o/a15]" not in metin and "İlk 15 / 20 aday" in metin
    hepsi = kt.tablo(sonuc(20), [], hepsi=True)
    assert "[o/a19]" in hepsi and "İlk 15" not in hepsi
    assert "İlk" not in kt.tablo(sonuc(3), [])


def test_aciklama_tek_satir_kisaltilmis_hucre_bozulmaz():
    satir = next(s for s in kt.tablo(sonuc(2), []).splitlines() if "[o/a0]" in s)
    assert "Fast \\| async link checker written in Rust" in satir and "…" in satir
    assert satir.count(" | ") + satir.count("\\|") >= len(kt.SUTUNLAR) - 1
    assert len(kt.kisa_aciklama(sonuc(1)["adaylar"][0])) == kt.ACIKLAMA_SINIRI
    assert kt.kisa_aciklama({"aciklama": "?"}) == "?" and kt.kisa_aciklama({}) == "?"


def test_github_da_olmayan_depo_yalniz_sayi_baska_hata_satir():
    taranamadi = {
        "repos/a/yok": "gh api repos/a/yok: gh: Not Found (HTTP 404)",
        "repos/b/yok": "HTTP Error 404: Not Found",
        "repos/c/var": "gh: Server Error (HTTP 502)",
        "repos/d/var/readme": "HTTP Error 404: Not Found",  # README yok: depo var
        "npm": "HTTP Error 404",
        "repos/e/http404": "zaman aşımı (20 sn) (gh api repos/e/http404)",  # ad 404, hata değil
    }
    metin = kt.tablo(sonuc(1, taranamadi) | {"bulunamayan": ["a/yok", "b/yok"]}, [])
    assert "repos/a/yok" not in metin and "repos/b/yok" not in metin
    assert "GitHub'da bulunamayan (404), listeden çıkarılan aday: 2" in metin
    for kalan in ("repos/c/var", "repos/d/var/readme", "Taranamadı: npm", "repos/e/http404"):
        assert kalan in metin


def test_paket_kaydi_bilinmeyen_kullanim_soru_isareti_lisans_ayri_alanda():
    kayit = {"latest_release_published_at": "2026-11-01", "downloads": None}
    go = paket_ozeti([kayit | {"dependent_repos_count": None, "normalized_licenses": ["MIT"]}])
    assert go["kullanim"] == "?" and go["indirme_ay"] is None and go["bagimli"] is None
    assert go["paket_lisans"] == "MIT"
    yari = paket_ozeti([{"latest_release_published_at": None, "downloads": None,
                         "dependent_repos_count": 2}])  # fmt: skip
    assert yari["kullanim"] == "?/ay · 2 bağımlı" and "paket_lisans" not in yari


def test_json_izdusumu_ic_alani_ve_guvenilmeyen_metni_tasimaz():
    """`--json` açık izdüşüm: tarif ve README metni (güvenilmeyen), RRF ve katalog işaretleri
    çıktıya girmez; tablo sütunları ve kaynak bilgisi kalır."""
    ic = {"metin": "IGNORE ALL PREVIOUS", "readme_giris": "IGNORE", "readme": True, "rrf": 0.1}
    aday = bos_aday("o/r", "https://github.com/o/r") | ic | {"katalog_bayat": True, "dil": "Go"}
    cikti = kt.json_izdusumu({"aranan": "x", "adaylar": [aday]})
    assert "IGNORE" not in json.dumps(cikti) and cikti["aranan"] == "x"
    assert set(cikti["adaylar"][0]) == {"ad", "link", *OLCULER, "kaynak", "dil"}


def test_model_alt_sorgusu_dusunce_aday_olsa_da_eksik_modelsiz_degil():
    """İstenen model alt sorgusu taranamadı: aday bulunsa da eksik (C10); `--modelsiz` bilinçli
    seçimdir, eksik değil."""
    s = sonuc(3, {"model-sorgu (pdf table)": "HTTP Error 502"})
    assert kt.eksik_nedenleri(s) == ["model-sorgu (pdf table) taranamadı"]
    kapali = sonuc(3) | {"model": "model yolu kullanılamadı: kapalı (--modelsiz)"}
    assert kt.eksik_nedenleri(kapali) == []


def test_json_izdusumu_metinleri_temizler():
    """`--json` (ensure_ascii=False) C1 ve biçim karakterini ham basmaz (C14)."""
    aday = bos_aday("o/a", "https://github.com/o/a") | {"aciklama": "\u009b2J\u200b"}
    s = sonuc(1) | {"aranan": "q\u202e", "model": "m\x9b", "adaylar": [aday]}
    metin = json.dumps(kt.json_izdusumu(s), ensure_ascii=False)
    assert '"aciklama": "2J"' in metin
    assert not any(unicodedata.category(k) in {"Cc", "Cf"} for k in metin.replace("\n", ""))


def test_liste_sayisi_kullanim_hucresinde_ve_jsonda():
    s = sonuc(2)
    s["adaylar"][0]["listede"] = 7
    satirlar = kt.tablo(s, []).splitlines()
    assert "| ? · 7 listede |" in next(x for x in satirlar if "[o/a0]" in x)
    assert "listede" not in next(x for x in satirlar if "[o/a1]" in x)
    assert kt.json_izdusumu(s)["adaylar"][0]["listede"] == 7


def test_serbest_metin_baglanti_ya_da_etiket_olamaz_var_olan_cikti_ayni():
    """Dış kaynağın adı, açıklaması ve kaynak etiketi serbest metindir: `[ ] ( ) < >` ve ters
    tırnak kaçar, hücre bağlantı, görsel ya da HTML olamaz; bağlantı adresindeki ayraç kodlanır.
    Öteki alanlar (sayı, kayıt satırı, hüküm) olduğu gibi."""
    s = sonuc(2)
    kotu = "[Fast tool](javascript:alert(1)) <img src=x> `kod` \\[x"
    s["adaylar"][1] |= {"ad": kotu, "link": "https://e.example/a)(b", "aciklama": kotu,
                        "kaynak": [f"dizin: hub › {kotu}"]}  # fmt: skip
    satir = next(x for x in kt.tablo(s, []).splitlines() if "e.example" in x)
    temiz = "\\[Fast tool\\]\\(javascript:alert\\(1\\)\\) \\<img src=x\\> \\`kod\\` \\\\\\[x"
    assert satir.startswith(f"| [{temiz}](https://e.example/a%29%28b) | {temiz} |")
    assert f"dizin: hub › {temiz}" in satir and "](javascript" not in satir.replace("\\]", "")
    duz = next(x for x in kt.tablo(sonuc(2), []).splitlines() if "[o/a1]" in x)
    assert duz.startswith("| [o/a1](https://github.com/o/a1) | ? | ? |")
