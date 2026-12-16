"""Paket yöneticisi dizininde yerel arama (saf, ağsız)."""

import re

from omurga.kesif.kurallar import paket, siralama, temel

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


def _coz(adres):
    """Sınama çözücüsü (gerçeği `kaynaklar.github_deposu`, G/Ç katmanında sınanır)."""
    m = re.search(r"github\.com/([\w-]+/[\w-]+)", adres) if isinstance(adres, str) else None
    return m.group(1) if m else None


def kayitlar():
    return paket.brew_kayitlari(FORMULLER, [{"token": "t", "desc": "Terminal app"}], KURULUM, _coz)


def test_brew_kaydi_depoya_cozulur_ve_kurulum_sayisi_okunur():
    tmux, kapp, scan = kayitlar()[:3]
    assert tmux[2:4] == ["tmux/tmux", 120345] and kapp[2] is None and scan[2] == "o/scan"


def test_secici_terim_genel_terimden_agir_basar():
    """Uzun cümlede seyrek terim (container) yaygın terimden (application) ağırdır: yalnız genel
    terimi taşıyan kayıtlar eşiği geçmez."""
    kumeler = siralama.kumeler("application vulnerabilities container image", SOZLUK)
    bulunan = [k[0] for _, k in paket.yerel_ara(kayitlar(), kumeler)]
    assert bulunan == ["scan"]


def test_brew_adayi_github_adayiyla_birlesir_ve_anlatimini_tasir():
    """Açıklaması zayıf yerleşik araç ("source code") Homebrew anlatımıyla ilgi kazanır."""
    kumeler = siralama.kumeler("terminal multiplexer", SOZLUK)
    (_, kayit), *_ = paket.yerel_ara(kayitlar(), kumeler)
    github = {"full_name": "tmux/tmux", "description": "tmux source code", "topics": []}
    adaylar = {}
    temel.ekle(adaylar, [temel.aday_repodan(github)], "github-arama")
    assert siralama.ilgi(adaylar["tmux/tmux"], kumeler) == 0
    temel.ekle(adaylar, [paket.brew_adayi(kayit, 1)], "homebrew")
    tmux = adaylar["tmux/tmux"]
    assert tmux["kaynak"] == ["github-arama", "homebrew"] and tmux["paketli"] == ["brew formula"]
    assert siralama.ilgi(tmux, kumeler) == 1 and tmux["brew_kurulum"] == 120345
    assert paket.paket_notu(tmux) == ["brew formula: 120.345 kurulum/30 gün"]


def _ara(kayitlar, sorgu):
    return [k[0] for _, k in paket.yerel_ara(kayitlar, siralama.kumeler(sorgu, SOZLUK))]


def _k(ad, aciklama, kurulum=0):
    return [ad, aciklama, None, kurulum, "formula"]


def test_kisa_sorguda_yari_ilgi_esigi_gecer_esitlikte_kurulumu_cok_once():
    """İki eşit ağırlıklı terim: birini taşıyan kayıt (ilgi 0,5) eşikte kalır; eşit ilgide kurulumu
    çok olan önce."""
    dolgu = [_k(f"f{i}", "filler") for i in range(10)]
    kayitlar = [_k("ikisi", "alpha beta", 1), _k("az", "alpha", 10), _k("cok", "beta", 500)]
    assert _ara(kayitlar + dolgu, "alpha beta") == ["ikisi", "cok", "az"]


def test_uzun_cumlede_en_az_iki_terim_ve_dusuk_esik():
    """Üçten çok terimde: tek seçici terimi taşıyan kayıt elenir (en az iki terim); iki yaygın
    terimi taşıyan ama ilgisi düşük kayıt da elenir (eşik)."""
    dolgu = [_k(f"f{i}", "apple banana") for i in range(10)]
    kayitlar = [_k("tek", "quantum"), _k("iyi", "quantum zebra"), _k("yaygin", "apple banana")]
    assert _ara(kayitlar + dolgu, "quantum zebra apple banana") == ["iyi"]
