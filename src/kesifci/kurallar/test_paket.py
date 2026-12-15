"""Paket yöneticisi dizininde yerel arama (saf, ağsız)."""

from omurga.kurallar import kesif, kesif_paket, kesif_sira

SOZLUK = {"dolgu": ["a", "for"], "diller": {}, "es_anlam": {}}
FORMULLER = [
    {
        "name": "tmux",
        "desc": "Terminal multiplexer",
        "homepage": "https://tmux.github.io/",
        "urls": {"head": {"url": "https://github.com/tmux/tmux.git"}},
    },
    {"name": "kapp", "desc": "Deploy application packages", "homepage": "https://x.dev"},
    {
        "name": "scan",
        "desc": "Vulnerability scanner for container images",
        "urls": {"stable": {"url": "https://github.com/o/scan/archive/v1.tar.gz"}},
    },
] + [{"name": f"app{i}", "desc": "an application", "homepage": ""} for i in range(20)]
KURULUM = {"formula": {"items": [{"formula": "tmux", "count": "120,345"}]}, "cask": {}}


def kayitlar():
    return kesif_paket.brew_kayitlari(FORMULLER, [{"token": "t", "desc": "Terminal app"}], KURULUM)


def test_brew_kaydi_depoya_cozulur_ve_kurulum_sayisi_okunur():
    tmux, kapp, scan = kayitlar()[:3]
    assert tmux[2:4] == ["tmux/tmux", 120345] and kapp[2] is None and scan[2] == "o/scan"


def test_secici_terim_genel_terimden_agir_basar():
    """Uzun cümlede seyrek terim (container) yaygın terimden (application) ağırdır: yalnız genel
    terimi taşıyan kayıtlar eşiği geçmez."""
    kumeler = kesif_sira.kumeler("application vulnerabilities container image", SOZLUK)
    bulunan = [k[0] for _, k in kesif_paket.yerel_ara(kayitlar(), kumeler)]
    assert bulunan == ["scan"]


def test_brew_adayi_github_adayiyla_birlesir_ve_anlatimini_tasir():
    """Açıklaması zayıf yerleşik araç ("source code") Homebrew anlatımıyla ilgi kazanır."""
    kumeler = kesif_sira.kumeler("terminal multiplexer", SOZLUK)
    (_, kayit), *_ = kesif_paket.yerel_ara(kayitlar(), kumeler)
    github = {"full_name": "tmux/tmux", "description": "tmux source code", "topics": []}
    adaylar = {}
    kesif.ekle(adaylar, [kesif.aday_repodan(github)], "github-arama")
    assert kesif_sira.ilgi(adaylar["tmux/tmux"], kumeler) == 0
    kesif.ekle(adaylar, [kesif_paket.brew_adayi(kayit, 1)], "homebrew")
    tmux = adaylar["tmux/tmux"]
    assert tmux["kaynak"] == ["github-arama", "homebrew"] and tmux["paketli"] == ["brew formula"]
    assert kesif_sira.ilgi(tmux, kumeler) == 1 and tmux["brew_kurulum"] == 120345
    assert kesif_paket.paket_notu(tmux) == ["brew formula: 120.345 kurulum/30 gün"]
