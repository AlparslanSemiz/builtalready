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
        ("topic:secret-scanner", "stars"),
        ("topic:secret", "stars"),
        ("topic:scanner", "stars"),
    ]
    ucu = kesif_sira.varyantlar("issue to pr agent python", SOZLUK)
    assert ucu[:2] == [
        ("issue pr agent language:python", None),
        ("issue pull request agent language:python", None),
    ]
    assert ("issue agent language:python", None) in ucu  # üç terimde bütün ikililer
    assert len(kesif_sira.varyantlar("a b c d e f g h", SOZLUK, azami=4)) == 4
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
