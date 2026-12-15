"""Sorgu genişletme, tekilleştirme ve sıralama (saf, ağsız)."""

from datetime import date

from omurga.kurallar import kesif, kesif_sira

SOZLUK = {
    "dolgu": ["to", "a", "tool"],
    "diller": {"python": "python"},
    "es_anlam": {"scanner": ["scanning"], "pr": ["pull request"]},
}
BUGUN = date(2026, 12, 14)


def test_varyantlar_dil_suzgeci_es_anlam_konu_ve_tavan():
    assert kesif_sira.varyantlar("secret scanner", SOZLUK) == [
        ("secret scanner", None),
        ("secret scanning", None),
        ("secret scanner in:name,description,readme", "stars"),  # iki terimde README de
        ("topic:secret-scanner", "stars"),
        ("secret scanner", "stars"),
        ("topic:secret", "stars"),
        ("topic:scanner", "stars"),
    ]
    ucu = kesif_sira.varyantlar("issue to pr agent python", SOZLUK)
    assert ucu[:2] == [
        ("issue pr agent language:python", None),
        ("issue pull request agent language:python", None),
    ]
    assert ("issue agent language:python", "stars") in ucu  # üç terimde bütün ikililer
    assert len(kesif_sira.varyantlar("a b c d e f g h", SOZLUK, azami=4)) == 4
    uzun = kesif_sira.varyantlar("record terminal sessions share", SOZLUK)
    assert ("record terminal sessions share", None) in uzun  # tam terimler olduğu gibi
    assert ("record terminal session share", None) in uzun  # eşi yoksa tekil
    assert ("terminal session", "stars") in uzun  # ikilide tekil biçim de
    assert kesif_sira.varyantlar("a tool to", SOZLUK) == []


def depo(ad, yildiz, aciklama, **ek):
    r = {"full_name": ad, "stargazers_count": yildiz, "description": aciklama, "topics": []}
    return kesif.aday_repodan(r | ek)


def test_paket_deposuna_cozulur_ve_github_adayiyla_birlesir():
    npm = {
        "package": {"name": "x-cli", "links": {"repository": "git+https://github.com/o/x.git"}},
        "downloads": {"monthly": 900},
    }
    adaylar = {}
    kesif.ekle(adaylar, [depo("o/X", 5, "x") | {"rrf": kesif_sira.rrf(1)}], "github-arama")
    kesif.ekle(adaylar, [kesif.npm_adayi(npm) | {"rrf": kesif_sira.rrf(2)}], "npm")
    kesif.ekle(adaylar, [kesif.crate_adayi({"name": "solo", "recent_downloads": 30})], "crates.io")
    assert adaylar["o/x"]["kaynak"] == ["github-arama", "npm"]
    assert adaylar["o/x"]["indirme_ay"] == 900 and adaylar["o/x"]["yildiz"] == 5
    assert adaylar["o/x"]["rrf"] == 1 / 11 + 1 / 12  # iki kaynağın sırası toplanır
    assert adaylar["solo"]["link"] == "https://crates.io/crates/solo"


def test_siralama_ilgi_ve_bakim_yalniz_yildiz_degil():
    kumeler = kesif_sira.kumeler("secret scanner", SOZLUK)
    unlu = depo("h/vault", 30000, "manage secrets", pushed_at="2026-12-01")
    dogru = depo("g/leaks", 3000, "secret scanning for git", pushed_at="2026-12-01")
    arsiv = depo("e/eski", 3000, "secret scanner", pushed_at="2019-01-01", archived=True)
    for a in (unlu, dogru, arsiv):
        a["kaynak"] = ["github-arama"]
        a["lisans"] = "MIT"
    sira = kesif_sira.sirala([unlu, arsiv, dogru], kumeler, BUGUN)
    assert [a["ad"] for a in sira] == ["g/leaks", "h/vault", "e/eski"]


def test_hn_yalniz_depo_baglantisi_ve_baslikta_terim():
    kumeler = kesif_sira.kumeler("secret scanner", SOZLUK)
    assert kesif_sira.hn_uygun("Show HN: a secret scanner", "https://github.com/a/b", kumeler)
    assert not kesif_sira.hn_uygun("Show HN: a secret scanner", "https://a.dev/blog", kumeler)
    assert not kesif_sira.hn_uygun("Show HN: my editor", "https://github.com/a/b", kumeler)


def test_kalite_notu_belirgin_ceza_eleme_degil():
    kumeler = kesif_sira.kumeler("secret scanner", SOZLUK)
    iyi = depo("o/a", 500, "secret scanner", pushed_at="2026-11-01")
    zayif = depo("o/b", 5, "secret scanner", pushed_at="2023-01-01")
    iyi["lisans"], zayif["lisans"] = "MIT", "NOASSERTION"
    for a in (iyi, zayif):
        a["kaynak"] = ["github-arama"]
    assert kesif_sira.kalite_notlari(iyi, BUGUN) == []
    assert kesif_sira.kalite_notlari(zayif, BUGUN) == [
        "2 yıldır güncelleme yok",
        "lisans belirsiz",
        "kullanım izi yok",
    ]
    assert kesif_sira.puan(iyi, kumeler, BUGUN) - kesif_sira.puan(zayif, kumeler, BUGUN) > 4.5
    assert [a["ad"] for a in kesif_sira.sirala([zayif], kumeler, BUGUN)] == ["o/b"]  # elenmez


def test_cumlede_ilgi_havuza_gore_yaygin_arac_ek_kaynagi_yener():
    """Uzun cümlede kimse bütün terimleri taşımaz (ilgi 0,5): ilgisi eşit iki aday arasında 100 bin
    yıldızlı yerleşik araç, 5 bin yıldızlı ama bir kaynakta daha görünen adayı geçer."""
    kumeler = kesif_sira.kumeler("bundle frontend modules", SOZLUK)
    unlu = depo("o/unlu", 100_000, "frontend tooling", pushed_at="2026-11-01")
    az = depo("o/az", 5_000, "frontend kit", pushed_at="2026-11-01")
    unlu["kaynak"], az["kaynak"] = ["github-arama"], ["github-arama", "npm"]
    for a in (unlu, az):
        a["lisans"] = "MIT"
    assert kesif_sira.ilgi(unlu, kumeler) == kesif_sira.ilgi(az, kumeler) < 1
    assert [a["ad"] for a in kesif_sira.sirala([az, unlu], kumeler, BUGUN)] == ["o/unlu", "o/az"]


def test_uzun_cumlede_guclu_ikililer_once_kisa_sorguda_yok_sayilir():
    uzun = "web server that sits in front of apps and gets tls certificates"
    guclu = [("tls", "certificates"), ("web", "front"), ("a", "b"), ("c", "d"), ("e", "f")]
    sorgular = [q for q, _ in kesif_sira.varyantlar(uzun, SOZLUK, guclu=guclu)]
    assert sorgular[:4] == ["tls certificates", "web front", "a b", "c d"]  # en çok yarısı
    assert "e f" not in sorgular and "web server" in sorgular  # komşu ikililer de kalır
    kisa = [q for q, _ in kesif_sira.varyantlar("secret scanner", SOZLUK, guclu=guclu)]
    assert "tls certificates" not in kisa


def test_komsu_konular_ilgili_adaylardan_sorguda_ve_genelde_olmayan():
    kumeler = kesif_sira.kumeler("secret scanner", SOZLUK)
    adaylar = [
        depo("o/a", 1, "secret scanner", topics=["secret-scanner", "leak-detection", "python"]),
        depo("o/b", 1, "secret scanning", topics=["leak-detection", "python", "dlp"]),
        depo("o/c", 1, "a game", topics=["dlp", "dlp"]),  # ilgisiz aday sayılmaz
    ]
    assert kesif_sira.komsu_konular(adaylar, kumeler, {"python"}) == ["leak-detection"]


def test_ilgi_cogul_ve_ek_farkini_tolere_eder():
    kumeler = kesif_sira.kumeler("dependency vulnerability scanner", SOZLUK)
    audit = depo("p/audit", 10, "audits dependency trees for known vulnerabilities")
    assert kesif_sira.ilgi(audit, kumeler) == 2 / 3  # vulnerability ~ vulnerabilities
    readme = (
        '<p><img src="l.png"></p>\n# T\n[![b](https://x/b.svg)](https://x) T is a [fast](#a) tool.'
    )
    assert kesif.readme_girisi(readme) == "T T is a fast tool."


def test_uzun_cumle_dolgu_atar_komsu_ikililer_once():
    """Doğal cümle: dolgu (tekil biçimiyle de: checks → check) düşer; beşten çok terimde bütün
    terimler birlikte aranmaz (VE eşleşmesi boş döner), cümlede komşu ikililer önce gelir."""
    sozluk = SOZLUK | {
        "dolgu": ["is", "there", "an", "existing", "tool", "that", "check", "in", "a", "my"]
    }
    cumle = "Is there an existing tool that checks known vulnerabilities in a container image?"
    assert kesif_sira.terimler(cumle, sozluk)[0] == [
        "known",
        "vulnerabilities",
        "container",
        "image",
    ]
    uzun = kesif_sira.varyantlar(cumle.replace("image", "image layers my searches"), sozluk)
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
        assert (ikili, "stars") in kesif_sira.varyantlar(sorgu, SOZLUK), sorgu
    assert kesif_sira.tekil("searches") == "search" and kesif_sira.tekil("process") == "process"


def test_kullanim_ekosistem_icinde_olceklenir_bilinmeyen_cezasiz():
    """npm indirmesi şişkin diye yalnız yıldızı ya da Homebrew kurulumu olan araç geride kalmaz;
    kanıtı olmayan ölçü ceza değildir (en güçlü kanıt sayılır)."""
    npm = {"yildiz": 300, "indirme_ay": 5_000_000, "eko": "npm"}  # eski toplamda öndeydi
    go = {"yildiz": 20_000, "brew_kurulum": 20_000}
    assert kesif_sira.kullanim(go) > kesif_sira.kullanim(npm)
    assert kesif_sira.kullanim({"yildiz": 20_000}) == kesif_sira.kullanim(go | {"bagimli": "?"})
    assert kesif_sira.kullanim({"yildiz": 10**7}) == 1.0


def test_kaba_kok_kisa_koke_inmez():
    """Kök en az dört harf (y düşünce beş), ss sonu çoğul değil: yanlış eşleşme olmaz."""
    for soz, metin in [
        ("string", "streaming api"),
        ("water", "watch files"),
        ("class", "clash royale"),
        ("proxy", "proximity sensor"),
    ]:
        assert kesif.gecen([soz], metin) == 0, soz
    assert kesif.gecen(["merges"], "merge github prs") == 1


def test_kaynastir_rrf_k10_esitlikte_ozgun_sira_model_katkisi_kaynakta():
    a, b, c = ({"ad": x, "kaynak": ["hn"]} for x in ("o/A", "o/b", "o/c"))
    ek = [{"ad": "O/C", "kaynak": ["npm"]}, {"ad": "o/d", "kaynak": ["npm"]}]
    sira = kesif_sira.kaynastir([a, b, c], [ek], [{"ad": "o/d", "kaynak": []}])
    # d: 1/12 + 1/11, c: 1/13 + 1/11, A: 1/11, b: 1/12 (adlar küçük harfle birleşir)
    assert [x["ad"] for x in sira] == ["o/d", "o/c", "o/A", "o/b"]
    assert c["kaynak"] == ["hn", "model-sorgu"] and a["kaynak"] == ["hn"]
    assert sira[0] is ek[1] and ek[1]["kaynak"] == ["npm", "model-sorgu", "model-ad"]
    assert kesif_sira.kaynastir([b, a], [], []) == [b, a]  # model katkısı yoksa sıra aynen
    dolgu = [{"ad": f"d/{i}", "kaynak": []} for i in range(11)]
    y = {"ad": "o/y", "kaynak": []}
    sira = kesif_sira.kaynastir([a, *dolgu, y], [[*dolgu[::-1], y]], [])
    assert sira.index(a) < sira.index(
        y
    )  # k = 10: tek 1. (1/11) iki 13.'yü (2/23) geçer; k = 60'ta geçmezdi


def test_rrf_sirasi_ad_listeleri_ve_kaynastirma_tarifi_birlestirir_sirayi_degistirmez():
    assert kesif_sira.rrf_sirasi([["a", "b", "c"], ["c", "d"], ["c"]]) == ["c", "a", "b", "d"]
    assert kesif_sira.rrf_sirasi([["x", "y"], ["y", "x"]]) == ["x", "y"]  # eşitlikte ilk görünen
    ozgun = [{"ad": "o/a", "kaynak": []}, {"ad": "o/b", "kaynak": [], "tarif": ["debian"]}]
    alt = [{"ad": "O/B", "kaynak": [], "tarif": ["awesome", "debian"]}, {"ad": "o/a", "kaynak": []}]
    sira = kesif_sira.kaynastir(ozgun, [alt], [])
    assert [x["ad"] for x in sira] == ["o/a", "o/b"] and sira[1] is ozgun[1]  # eşit puan
    assert sira[1]["tarif"] == ["debian", "awesome"] and "tarif" not in sira[0]
