"""Sorgu genişletme, tekilleştirme ve sıralama (saf, ağsız)."""

import math
import re
from datetime import date

import pytest

from omurga.kesif.kurallar import siralama, temel

SOZLUK = {
    "dolgu": ["to", "a", "tool"],
    "diller": {"python": "python"},
    "es_anlam": {"scanner": ["scanning"], "pr": ["pull request"]},
}
BUGUN = date(2026, 12, 14)


def test_varyantlar_dil_suzgeci_es_anlam_konu_ve_tavan():
    assert siralama.varyantlar("secret scanner", SOZLUK) == [
        ("secret scanner", None),
        ("secret scanning", None),
        ("secret scanner in:name,description,readme", "stars"),  # iki terimde README de
        ("topic:secret-scanner", "stars"),
        ("secret scanner", "stars"),
        ("topic:secret", "stars"),
        ("topic:scanner", "stars"),
    ]
    ucu = siralama.varyantlar("issue to pr agent python", SOZLUK)
    assert ucu[:2] == [
        ("issue pr agent language:python", None),
        ("issue pull request agent language:python", None),
    ]
    assert ("issue agent language:python", "stars") in ucu  # üç terimde bütün ikililer
    assert len(siralama.varyantlar("a b c d e f g h", SOZLUK, azami=4)) == 4
    uzun = siralama.varyantlar("record terminal sessions share", SOZLUK)
    assert ("record terminal sessions share", None) in uzun  # tam terimler olduğu gibi
    assert ("record terminal session share", None) in uzun  # eşi yoksa tekil
    assert ("terminal session", "stars") in uzun  # ikilide tekil biçim de
    assert siralama.varyantlar("a tool to", SOZLUK) == []


def depo(ad, yildiz, aciklama, **ek):
    r = {"full_name": ad, "stargazers_count": yildiz, "description": aciklama, "topics": []}
    return temel.aday_repodan(r | ek)


def _coz(adres):
    """Sınama çözücüsü (gerçeği `kaynaklar.github_deposu`, G/Ç katmanında sınanır)."""
    m = re.search(r"github\.com/([\w-]+/[\w-]+)", adres) if isinstance(adres, str) else None
    return m.group(1) if m else None


def test_paket_deposuna_cozulur_ve_github_adayiyla_birlesir():
    npm = {
        "package": {"name": "x-cli", "links": {"repository": "git+https://github.com/o/x.git"}},
        "downloads": {"monthly": 900},
    }
    adaylar = {}
    temel.ekle(adaylar, [depo("o/X", 5, "x") | {"rrf": siralama.rrf(1)}], "github-arama")
    temel.ekle(adaylar, [temel.npm_adayi(npm, _coz) | {"rrf": siralama.rrf(2)}], "npm")
    temel.ekle(
        adaylar, [temel.crate_adayi({"name": "solo", "recent_downloads": 30}, _coz)], "crates.io"
    )
    assert adaylar["o/x"]["kaynak"] == ["github-arama", "npm"]
    assert adaylar["o/x"]["indirme_ay"] == 900 and adaylar["o/x"]["yildiz"] == 5
    assert adaylar["o/x"]["rrf"] == 1 / 11 + 1 / 12  # iki kaynağın sırası toplanır
    assert adaylar["solo"]["link"] == "https://crates.io/crates/solo"


def test_siralama_ilgi_ve_bakim_yalniz_yildiz_degil():
    kumeler = siralama.kumeler("secret scanner", SOZLUK)
    unlu = depo("h/vault", 30000, "manage secrets", pushed_at="2026-12-01")
    dogru = depo("g/leaks", 3000, "secret scanning for git", pushed_at="2026-12-01")
    arsiv = depo("e/eski", 3000, "secret scanner", pushed_at="2019-01-01", archived=True)
    for a in (unlu, dogru, arsiv):
        a["kaynak"] = ["github-arama"]
        a["lisans"] = "MIT"
    sira = siralama.sirala([unlu, arsiv, dogru], kumeler, BUGUN)
    assert [a["ad"] for a in sira] == ["g/leaks", "h/vault", "e/eski"]


def test_hn_yalniz_depo_baglantisi_ve_baslikta_terim():
    kumeler = siralama.kumeler("secret scanner", SOZLUK)
    assert siralama.hn_uygun("Show HN: a secret scanner", "https://github.com/a/b", kumeler)
    assert not siralama.hn_uygun("Show HN: a secret scanner", "https://a.dev/blog", kumeler)
    assert not siralama.hn_uygun("Show HN: my editor", "https://github.com/a/b", kumeler)


def test_kalite_notu_belirgin_ceza_eleme_degil():
    kumeler = siralama.kumeler("secret scanner", SOZLUK)
    iyi = depo("o/a", 500, "secret scanner", pushed_at="2026-11-01")
    zayif = depo("o/b", 5, "secret scanner", pushed_at="2023-01-01")
    iyi["lisans"], zayif["lisans"] = "MIT", "NOASSERTION"
    for a in (iyi, zayif):
        a["kaynak"] = ["github-arama"]
    assert siralama.kalite_notlari(iyi, BUGUN) == []
    assert siralama.kalite_notlari(zayif, BUGUN) == [
        "2 yıldır güncelleme yok",
        "lisans belirsiz",
        "kullanım izi yok",
    ]
    assert siralama.puan(iyi, kumeler, BUGUN) - siralama.puan(zayif, kumeler, BUGUN) > 4.5
    assert [a["ad"] for a in siralama.sirala([zayif], kumeler, BUGUN)] == ["o/b"]  # elenmez


def test_cumlede_ilgi_havuza_gore_yaygin_arac_ek_kaynagi_yener():
    """Uzun cümlede kimse bütün terimleri taşımaz (ilgi 0,5): ilgisi eşit iki aday arasında 100 bin
    yıldızlı yerleşik araç, 5 bin yıldızlı ama bir kaynakta daha görünen adayı geçer."""
    kumeler = siralama.kumeler("bundle frontend modules", SOZLUK)
    unlu = depo("o/unlu", 100_000, "frontend tooling", pushed_at="2026-11-01")
    az = depo("o/az", 5_000, "frontend kit", pushed_at="2026-11-01")
    unlu["kaynak"], az["kaynak"] = ["github-arama"], ["github-arama", "npm"]
    for a in (unlu, az):
        a["lisans"] = "MIT"
    assert siralama.ilgi(unlu, kumeler) == siralama.ilgi(az, kumeler) < 1
    assert [a["ad"] for a in siralama.sirala([az, unlu], kumeler, BUGUN)] == ["o/unlu", "o/az"]


def test_uzun_cumlede_guclu_ikililer_once_kisa_sorguda_yok_sayilir():
    uzun = "web server that sits in front of apps and gets tls certificates"
    guclu = [("tls", "certificates"), ("web", "front"), ("a", "b"), ("c", "d"), ("e", "f")]
    sorgular = [q for q, _ in siralama.varyantlar(uzun, SOZLUK, guclu=guclu)]
    assert sorgular[:4] == ["tls certificates", "web front", "a b", "c d"]  # en çok yarısı
    assert "e f" not in sorgular and "web server" in sorgular  # komşu ikililer de kalır
    kisa = [q for q, _ in siralama.varyantlar("secret scanner", SOZLUK, guclu=guclu)]
    assert "tls certificates" not in kisa


def test_komsu_konular_ilgili_adaylardan_sorguda_ve_genelde_olmayan():
    kumeler = siralama.kumeler("secret scanner", SOZLUK)
    adaylar = [
        depo("o/a", 1, "secret scanner", topics=["secret-scanner", "leak-detection", "python"]),
        depo("o/b", 1, "secret scanning", topics=["leak-detection", "python", "dlp"]),
        depo("o/c", 1, "a game", topics=["dlp", "dlp"]),  # ilgisiz aday sayılmaz
    ]
    assert siralama.komsu_konular(adaylar, kumeler, {"python"}) == ["leak-detection"]


def test_ilgi_cogul_ve_ek_farkini_tolere_eder():
    kumeler = siralama.kumeler("dependency vulnerability scanner", SOZLUK)
    audit = depo("p/audit", 10, "audits dependency trees for known vulnerabilities")
    assert siralama.ilgi(audit, kumeler) == 2 / 3  # vulnerability ~ vulnerabilities
    readme = (
        '<p><img src="l.png"></p>\n# T\n[![b](https://x/b.svg)](https://x) T is a [fast](#a) tool.'
    )
    assert temel.readme_girisi(readme) == "T T is a fast tool."


def test_uzun_cumle_dolgu_atar_komsu_ikililer_once():
    """Doğal cümle: dolgu (tekil biçimiyle de: checks → check) düşer; beşten çok terimde bütün
    terimler birlikte aranmaz (VE eşleşmesi boş döner), cümlede komşu ikililer önce gelir."""
    sozluk = SOZLUK | {
        "dolgu": ["is", "there", "an", "existing", "tool", "that", "check", "in", "a", "my"]
    }
    cumle = "Is there an existing tool that checks known vulnerabilities in a container image?"
    assert siralama.terimler(cumle, sozluk)[0] == [
        "known",
        "vulnerabilities",
        "container",
        "image",
    ]
    uzun = siralama.varyantlar(cumle.replace("image", "image layers my searches"), sozluk)
    assert [q for q, _ in uzun[:4]] == [  # uzun cümlede önce bütün komşu ikililerin özgünü
        "known vulnerabilities",
        "vulnerabilities container",
        "container image",
        "image layers",
    ]
    assert len(uzun) == 8 and all(" " in q and "in:" not in q for q, _ in uzun)  # yalnız ikili


def test_ikililer_adin_ozgun_bicimini_arar():
    """s ile biten ad (kubernetes, postgres, jenkins) tekilleşip bozulsa da özgün biçimi aranır."""
    for sorgu, ikili in [
        ("kubernetes development loop", "kubernetes development"),
        ("postgres backup", "postgres backup"),
        ("jenkins pipeline linter", "jenkins pipeline"),
    ]:
        assert (ikili, "stars") in siralama.varyantlar(sorgu, SOZLUK), sorgu
    assert siralama.tekil("searches") == "search" and siralama.tekil("process") == "process"


def test_kullanim_ekosistem_icinde_olceklenir_bilinmeyen_cezasiz():
    """npm indirmesi şişkin diye yalnız yıldızı ya da Homebrew kurulumu olan araç geride kalmaz;
    kanıtı olmayan ölçü ceza değildir (en güçlü kanıt sayılır)."""
    npm = {"yildiz": 300, "indirme_ay": 5_000_000, "eko": "npm"}  # eski toplamda öndeydi
    go = {"yildiz": 20_000, "brew_kurulum": 20_000}
    assert siralama.kullanim(go) > siralama.kullanim(npm)
    assert siralama.kullanim({"yildiz": 20_000}) == siralama.kullanim(go | {"bagimli": "?"})
    assert siralama.kullanim({"yildiz": 10**7}) == 1.0


def test_kaba_kok_kisa_koke_inmez():
    """Kök en az dört harf (y düşünce beş), ss sonu çoğul değil: yanlış eşleşme olmaz."""
    for soz, metin in [
        ("string", "streaming api"),
        ("water", "watch files"),
        ("class", "clash royale"),
        ("proxy", "proximity sensor"),
    ]:
        assert temel.gecen([soz], metin) == 0, soz
    assert temel.gecen(["merges"], "merge github prs") == 1


def test_kaynastir_rrf_k10_esitlikte_ozgun_sira_model_katkisi_kaynakta():
    a, b, c = ({"ad": x, "kaynak": ["hn"]} for x in ("o/A", "o/b", "o/c"))
    ek = [{"ad": "O/C", "kaynak": ["npm"]}, {"ad": "o/d", "kaynak": ["npm"]}]
    sira = siralama.kaynastir([a, b, c], [ek], [{"ad": "o/d", "kaynak": []}])
    # özgün yarım oy: d 1/12 + 1/11, c 0,5/13 + 1/11, A 0,5/11, b 0,5/12 (küçük harfle birleşir)
    assert [x["ad"] for x in sira] == ["o/d", "o/c", "o/A", "o/b"]
    assert c["kaynak"] == ["hn", "model-sorgu"] and a["kaynak"] == ["hn"]
    assert sira[0] is ek[1] and ek[1]["kaynak"] == ["npm", "model-sorgu", "model-ad"]
    assert siralama.kaynastir([b, a], [], []) == [b, a]  # model katkısı yoksa sıra aynen
    dolgu = [{"ad": f"d/{i}", "kaynak": []} for i in range(11)]
    y = {"ad": "o/y", "kaynak": []}
    sira = siralama.kaynastir([], [[a, *dolgu, y], [*dolgu[::-1], y]], [])
    assert sira.index(a) < sira.index(
        y
    )  # k = 10: tek 1. (1/11) bir 13. ve bir 12.'yi (1/23 + 1/22) geçer; k = 60'ta geçmezdi
    sira = siralama.kaynastir([a, *dolgu, y], [[*dolgu[::-1], y]], [])
    assert sira.index(y) < sira.index(a)  # özgünün 1.'si yarım oy (0,5/11) < 0,5/23 + 1/22


def test_rrf_sirasi_ad_listeleri_ve_kaynastirma_tarifi_birlestirir_sirayi_degistirmez():
    assert siralama.rrf_sirasi([["a", "b", "c"], ["c", "d"], ["c"]]) == ["c", "a", "b", "d"]
    assert siralama.rrf_sirasi([["x", "y"], ["y", "x"]]) == ["x", "y"]  # eşitlikte ilk görünen
    assert siralama.rrf_sirasi([["x", "y"], ["y", "x"]], [0.5]) == ["y", "x"]  # yarım oy
    ozgun = [{"ad": "o/a", "kaynak": []}, {"ad": "o/b", "kaynak": [], "tarif": ["debian"]}]
    alt = [{"ad": "O/B", "kaynak": [], "tarif": ["awesome", "debian"]}, {"ad": "o/a", "kaynak": []}]
    sira = siralama.kaynastir(ozgun, [alt], [])
    # özgün yarım oy: b 0,5/12 + 1/11 > a 0,5/11 + 1/12; satır ilk göründüğü (özgün) listeden
    assert [x["ad"] for x in sira] == ["o/b", "o/a"] and sira[0] is ozgun[1]
    assert sira[0]["tarif"] == ["debian", "awesome"] and "tarif" not in sira[1]


def test_kaynastir_soru_isaretli_hucreyi_sonraki_listeden_doldurur_sirayi_degistirmez():
    """Model yolu: aday ilk özgün listede (brew'dan, ölçüsüz) gelir, ad tahmini katalogdan dolu
    gelir; tablo '?' değil bilinen değeri gösterir. Sıra yalnız RRF'tendir (denetçi B3)."""
    brew = temel.bos_aday("o/a", "https://github.com/o/a") | {"yildiz": "?", "lisans": "?"}
    katalog = temel.bos_aday("o/a", "https://github.com/o/a") | {"yildiz": 900, "lisans": "MIT"}
    katalog |= {"aciklama": "JSON Schema CLI", "son_itme": None}
    oteki = [temel.bos_aday(f"o/b{i}", f"https://github.com/o/b{i}") for i in range(2)]
    ozgun = [oteki[0], brew, oteki[1]]
    sonuc = siralama.kaynastir(ozgun, [[oteki[1]]], [katalog])
    sira = siralama.rrf_sirasi(
        [["o/b0", "o/a", "o/b1"], ["o/b1"], ["o/a"]], [siralama.OZGUN_AGIRLIGI]
    )
    assert [a["ad"] for a in sonuc] == sira
    dolan = next(a for a in sonuc if a["ad"] == "o/a")
    assert dolan is brew and (dolan["yildiz"], dolan["lisans"]) == (900, "MIT")
    assert dolan["aciklama"] == "JSON Schema CLI" and dolan["son_itme"] == "?"


def test_turkce_buyuk_i_arama_terimini_bozmaz():
    """'İzmir' 'zmir' olmaz (lower'ın eklediği U+0307 atılır); I → ı yapılmaz (API, CLI kalır)."""
    sozluk = {"dolgu": [], "diller": {}, "es_anlam": {}}
    assert siralama.terimler("İzmir hava DURUMU CLI API", sozluk)[0] == [
        "izmir",
        "hava",
        "durumu",
        "cli",
        "api",
    ]
    assert temel.kelimeler("İSTANBUL trafik") == ["istanbul", "trafik"]
    assert temel.gecen(["izmir"], "İzmir weather station") == 1


def _yalin(**ek):
    """Puanın her bileşeni sıfır olan aday: ilgi 1, kullanım ve kalite notu yok, tek kaynak."""
    return temel.bos_aday("o/a", "") | {"metin": "secret scanner", "kaynak": ["github-arama"]} | ek


def test_puan_bileseni_tek_tek_ilgi_rrf_bakim_arsiv_komsu():
    """Sıralama puanının her bileşeni ayrı vaka: yalnız o bileşeni farklı iki adayın puan farkı."""
    k = siralama.kumeler("secret scanner", SOZLUK)

    def puan(**ek):
        return siralama.puan(_yalin(**ek), k, BUGUN)

    assert puan() == 4.0 and puan(metin="other") == 0.0  # ilgi 4 katsayısıyla
    assert puan(rrf=0.1) - puan() == pytest.approx(0.8)  # kaynak sırası 8 katsayısıyla
    assert puan(son_itme="2026-06-01") - puan(son_itme="2025-08-01") == 1.0  # son bir yıl bakımı
    assert puan() - puan(arsiv=True) == 3.0  # arşiv: not cezası ve iki kat
    assert puan(kaynak=["github-arama", "komşu (topic:x)"]) == puan()  # komşu kaynak sayılmaz
    assert puan(kaynak=["github-arama", "npm"]) - puan() == 1.5


def test_esit_puanda_yildizli_once():
    k = siralama.kumeler("secret scanner", SOZLUK)
    az, cok = (
        _yalin(ad=ad, yildiz=y, indirme_ay=10**12) for ad, y in (("o/az", 10), ("o/cok", 900))
    )
    assert siralama.puan(az, k, BUGUN) == siralama.puan(cok, k, BUGUN)
    assert [a["ad"] for a in siralama.sirala([az, cok], k, BUGUN)] == ["o/cok", "o/az"]


def test_kullanim_tavani_ekosisteme_gore_ilgi_ayiriciyi_bosluk_sayar():
    npm, cargo = ({"yildiz": "?", "indirme_ay": 10**6, "eko": e} for e in ("npm", "cargo"))
    assert siralama.kullanim(cargo) == pytest.approx(math.log10(1 + 10**6) / 7.5)
    assert siralama.kullanim(npm) == pytest.approx(math.log10(1 + 10**6) / 9.5)
    kumeler = siralama.kumeler("secret scanner", SOZLUK)
    assert siralama.ilgi({"ad": "o/secret_scanner"}, kumeler) == 1.0  # _ - / boşluk sayılır


def test_tekil_dort_harf_ve_kisasina_dokunmaz():
    assert [siralama.tekil(s) for s in ("apis", "logs", "bus", "tools")] == [
        "apis", "logs", "bus", "tool"
    ]  # fmt: skip


@pytest.mark.parametrize(
    "link", ["https://github.com/a", "https://github.com/a/b/issues/1",
             "https://github.com/a/b/blob/x.md", "https://gist.github.com/a/b"],
)  # fmt: skip
def test_hn_depo_disi_github_baglantisi_aday_olmaz(link):
    kumeler = siralama.kumeler("secret scanner", SOZLUK)
    assert not siralama.hn_uygun("Show HN: a secret scanner", link, kumeler)
    assert siralama.hn_uygun("Show HN: a secret scanner", "https://github.com/a/b/", kumeler)


def _a(ad: str, itme: str = "2026-12-01", yildiz: int = 30, **ek: object) -> temel.Aday:
    return {"ad": ad, "yildiz": yildiz, "son_itme": itme, "son_surum": "?"} | ek


def test_olu_eski_ve_kullanimsiz_ya_da_arsivli_bitmis_ama_kullanilan_degil():
    assert siralama.olu(_a("o/eski", "2021-04-22"), BUGUN)
    assert siralama.olu(_a("o/arsiv", arsiv=True), BUGUN)
    assert not siralama.olu(_a("o/yeni"), BUGUN)
    assert not siralama.olu(_a("o/sabit", "2021-01-01", 5000), BUGUN)  # bitmiş, çok kullanılan
    assert not siralama.olu(_a("o/indir", "2021-01-01", eko="pypi", indirme_ay=50_000), BUGUN)
    assert not siralama.olu(_a("o/surum", "2021-01-01", son_surum="2026-01-01"), BUGUN)
    assert not siralama.olu(_a("o/tarihsiz", "?"), BUGUN)


def test_olu_aday_on_canli_adayin_ardina_eleme_yok():
    olu = [_a("o/olu1", "2019-01-01"), _a("o/olu2", "2019-01-01")]
    canli = [_a(f"o/c{i}") for i in range(12)]
    sira = [a["ad"] for a in siralama.olu_geriye([*olu, *canli], BUGUN)]
    assert sira[:10] == [f"o/c{i}" for i in range(10)]
    assert sira[10:12] == ["o/olu1", "o/olu2"] and len(sira) == 14
    kisa = [a["ad"] for a in siralama.olu_geriye([olu[0], *canli[:3]], BUGUN)]
    assert kisa == ["o/c0", "o/c1", "o/c2", "o/olu1"]  # yeterince canlı yoksa sona
