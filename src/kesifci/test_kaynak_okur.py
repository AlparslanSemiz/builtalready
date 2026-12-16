"""Kaynak dizini okuyucuları: her biçimden ortak satır; bölüm yolu, GitHub önceliği, dışlanan
bölüm, gürültü adresi, Stack Exchange'te puan süzgeci ve kişisel alanın okunmaması."""

import re
import time

import pytest

from omurga.kesif import kaynak_okur as ko
from omurga.kesif.tarif import github_adi

MD = """# Awesome X
## Contents
- [Backup](#backup)
## ► Backup
* ⭐ **[Restic](https://restic.net/)** - Fast backups / [GitHub](https://github.com/restic/restic)
- [Borg](https://borgbackup.org) - Dedup ![b](https://img.shields.io/x.svg)
### Cloud
- [Rclone](https://rclone.org) - Sync to cloud
```
- [Kod](https://kod.example) - kod bloğu içi
```
## Torrent Sites
- [Kotu](https://kotu.example) - indirme
| [Tablo](https://tablo.example) | tablo satırı |
"""


def test_markdown_bolum_yolu_github_onceligi_ve_disari_kalanlar():
    satirlar = list(ko.markdown(MD, "https://h.example/x", re.compile("(?i)torrent")))
    assert [s.ad for s in satirlar] == ["Restic", "Borg", "Rclone"]
    restic, borg, rclone = satirlar
    assert (
        restic.bolum == "Awesome X › Backup" and restic.adres == "https://github.com/restic/restic"
    )
    assert restic.aciklama.startswith("Fast backups") and restic.bolum_adres.endswith("#backup")
    assert borg.adres == "https://borgbackup.org" and "shields" not in borg.aciklama
    assert rclone.bolum == "Awesome X › Backup › Cloud"
    assert [s.ad for s in ko.markdown(MD, "k")][-2:] == ["Kotu", "Tablo"]  # süzgeçsiz hepsi


def test_cncf_birincil_depo_yoksa_ana_sayfa():
    madde = {"category": "Provisioning", "subcategory": "Automation", "name": "Airship",
             "homepage_url": "https://airshipit.org/",
             "repositories": [{"url": "https://github.com/airshipit/treasuremap"}]}  # fmt: skip
    adresler = [getattr(ko.cncf(m), "adres", None) for m in (madde, madde | {"repositories": None})]
    assert adresler == ["https://github.com/airshipit/treasuremap", "https://airshipit.org/"]
    assert ko.cncf({"name": "adressiz"}) is None


def test_duz_yaml_koleksiyon_ve_konu():
    koleksiyon = "---\nitems:\n - psf/black\n - https://x.example/t\n - kotu yol\n" \
        "display_name: Linters\n---\nClean code tools.\n"  # fmt: skip
    satirlar = ko.koleksiyon(koleksiyon, "https://github.com/collections/l", "l")
    assert [(s.bolum, s.adres) for s in satirlar] == [
        ("Linters", "https://github.com/psf/black"),
        ("Linters", "https://x.example/t"),
    ]
    assert satirlar[0].aciklama == "Clean code tools."
    oss = "id: 1\nname: GA Alternative\nitems:\n  - matomo-org/matomo\n"
    assert ko.koleksiyon(oss, "https://o.example", "1-ga")[0].bolum == "GA Alternative"
    konu = ko.konu(
        "---\ndisplay_name: Docker\nshort_description: Containers.\n---\nMore.", "docker"
    )
    assert konu.adres == konu.bolum_adres == "https://github.com/topics/docker"
    assert konu.aciklama == "Containers. More."


def test_csv_satiri():
    s = ko.csv_satiri({"category": "dev", "name": "t", "git": "https://github.com/a/t",
                       "homepage": "", "description": "d"}, "https://k")  # fmt: skip
    assert s == ko.Satir("dev", "https://k#dev", "t", "https://github.com/a/t", "d")
    assert ko.csv_satiri({"name": "adressiz"}, "k") is None
    iki = ko.csv_satiri(
        {"name": "t", "git": "https://g.example", "homepage": "https://h.example"}, "k"
    )
    assert iki and iki.adres == "https://g.example"  # depo ana sayfadan önce


def test_soru_puan_suzgeci_gurultu_ve_kisisel_alan():
    soru = {
        "link": "https://softwarerecs.stackexchange.com/questions/1", "title": "Need &amp; a tool",
        "body": "<p>I want <b>backup</b></p>", "owner": {"display_name": "Kisi Adi"},
        "answers": [
            {"score": 3, "body": '<a href="https://restic.net/">Restic</a> and '
                                 '<a href="https://stackoverflow.com/q/1">SO</a>',
             "owner": {"display_name": "Cevapci"}},
            {"score": 0, "body": '<a href="https://sifir.example">Sifir</a>'},
            {"score": 2}, "bozuk",
        ],
    }  # fmt: skip
    satirlar = ko.soru(soru)
    assert [s.ad for s in satirlar] == ["Need & a tool", "Restic"]
    assert satirlar[0].adres == satirlar[0].bolum_adres  # soru: maden adresi
    assert satirlar[1].aciklama == "Need & a tool I want backup"
    assert not any("Kisi" in str(s) or "Cevapci" in str(s) for s in satirlar)
    assert ko.soru({"link": "ftp://x"}) == []


def test_anahtar_ve_http_mi():
    assert ko.anahtar("https://GitHub.com/Restic/Restic/") == "restic/restic"
    assert ko.anahtar("https://www.Borg.org/Docs/") == "borg.org/docs"
    assert not ko.http_mi("https://img.shields.io/x") and not ko.http_mi("mailto:a@b")
    assert ko.http_mi("http://a.example/x")


def test_genel_bag_yazisi_ad_olmaz_sorgu_ayri_sayfa():
    md = "## R\n- [[Paper](https://p.example/x)] [Tool](https://t.example) - d\n- [GitHub](https://g.example)\n"
    assert [(s.ad, s.adres) for s in ko.markdown(md, "k")] == [("Tool", "https://t.example")]
    assert ko.anahtar("https://o.example/f?id=1") != ko.anahtar("https://o.example/f?id=2")
    assert ko.genel_mi("📄 Paper:") and not ko.genel_mi("Papers With Code")
    assert [s.bolum for s in ko.markdown("## Yedek ## \n- [T](https://t.example)", "k")] == [
        "Yedek"
    ]


def test_best_of_html_satiri():
    md = (
        '## Data\n<details><summary><b><a href="https://github.com/ijl/orjson">orjson</a></b> '
        '(🥈34) - Fast JSON. <code><a href="http://bit.ly/x">Apache-2</a></code></summary>\n'
    )
    (s,) = ko.markdown(md, "https://github.com/o/best-of-python")
    assert (s.ad, s.adres, s.bolum) == ("orjson", "https://github.com/ijl/orjson", "Data")
    assert s.aciklama.startswith("orjson (🥈34) - Fast JSON")


@pytest.mark.parametrize(
    ("adres", "guvenli"),
    [
        ("https://borgbackup.org", True),
        ("https://docs.example.com/tools/x?y=1#z", True),
        ("https://xn--bcher-kva.example", True),
        ("http://borgbackup.org", False),
        ("javascript:alert(1)", False),
        ("https://user:pw@example.com", False),
        ("https://user@example.com", False),
        ("https://example.com:8443/x", False),
        ("https://127.0.0.1/x", False),
        ("https://2130706433/", False),
        ("https://[::1]/", False),
        ("https://localhost/x", False),
        ("https://a.localhost/x", False),
        ("https://example.com\\@evil.com", False),
        ("https://exa mple.com", False),
        ("https://example.com/\x1b2J", False),
        ("https://example.com/a\\b", False),
        ("https://example.com/" + "a" * 490, False),
        ("https://example.com/a)](javascript:x)", False),  # Markdown bağlantısını kıramaz
        (None, False),
    ],
)
def test_guvenli_adres(adres, guvenli):
    assert ko.guvenli_adres(adres) is guvenli


KOTU_SATIRLAR = [  # her kalıbın bilinen kötü girdisi (eski kalıplarla satır başına saniyeler)
    "# x" + " " * 40_000 + "y",  # BASLIK: tembel grup ve sondaki boşluk
    "# x" + " #" * 20_000 + "y",
    "- [a](https://a.example) " + "<" * 40_000,  # ETIKET
    "- " + "<a " * 13_000,  # HTML_BAG
    "- " + '<a href="https://x.example">' * 1_500,
    "- " + "[a](https://x" * 3_000,  # BAG
    "- " + "[" * 40_000,
    "- [a](https://a.example) " + "a" * 40_000,  # GitHub adresi arayan kalıp
    "- [a](https://a.example) " + "/ " * 20_000 + "x",  # ISARET
    "- x" + " " * 40_000 + "y",  # YAML_MADDE
]


def test_kotu_niyetli_buyuk_belge_dogrusal_surede():
    """1 MB'lık kötü niyetli README, YAML ve Stack Exchange gövdesi 1 sn altında işlenir (sınamada
    gevşek sınır: yavaş makinede kırılmasın, karesel kalıp yine kırılır); her kalıp satır sınırı
    olmadan da doğrusal; uzun satır `SATIR_BOYU`'nda kesilir."""
    belge = "\n".join(KOTU_SATIRLAR + [s[:4000] for s in KOTU_SATIRLAR] * 20)[:800_000]
    belge += "\n" + "<" * 200_000  # sonda kapanmayan etiket: tek alanda (başlık, gövde) de
    bas = time.perf_counter()
    satirlar = list(ko.markdown(belge, "https://k.example"))
    ko.duz_yaml("items:\n" + belge)
    ko.soru({"link": "https://q.example/1", "title": belge, "body": belge,
             "answers": [{"score": 2, "body": belge}]})  # fmt: skip
    for satir in KOTU_SATIRLAR:  # satır sınırı olmadan, kalıp kalıp
        ko.BASLIK.match(satir)
        ko.YAML_MADDE.match(satir)
        github_adi(satir)
        ko.duz(satir, len(satir))
        list(ko.HTML_BAG.finditer(satir))
    assert time.perf_counter() - bas < 3
    assert len(satirlar) > 20
    gec = "- " + "x" * ko.SATIR_BOYU + " [Geç](https://gec.example)"
    assert list(ko.markdown(f"# B\n{gec}", "https://k")) == []
