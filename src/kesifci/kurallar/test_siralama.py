"""Sorgu genişletme, tekilleştirme ve sıralama (saf, ağsız)."""

import time
from datetime import date

import pytest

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
    assert ("record share", "stars") in uzun  # dört terimde komşu olmayan ikili de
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


@pytest.mark.parametrize(
    "kotu", ["<" * 200_000, "```" + "x" * 200_000, "[" * 200_000, "<!--" * 50_000]
)
def test_readme_girisi_kotu_niyetli_girdide_hizli(kotu):
    basla = time.perf_counter()
    kesif.readme_girisi(kotu)
    assert time.perf_counter() - basla < 0.5
