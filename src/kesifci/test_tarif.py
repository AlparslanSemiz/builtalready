"""İhtiyaç metni ayrıştırması: eşleme yalnız GitHub bağlantısıyla (ada göre tahmin yok), anlamsız
ikili düşer, güvenilmeyen JSON biçim dışıysa aday olmaz."""

import time

from omurga.kesif import tarif as kt

SOURCES = """Package: tmux
Binary: tmux
Homepage: https://github.com/tmux/tmux

Package: ortak
Binary: ortak-bin, tmux
Vcs-Git: https://github.com/baska/ortak.git

Package: adsiz
Binary: adsiz
Homepage: https://example.org/adsiz

Package: sahte
Binary: sahte
Homepage: https://github.com/sponsors/biri
"""
CEVIRI = """Package: ortak-bin
Description-md5: 0
Description-en: Common helper
 Long line one.
 .
 Long line two.

Package: adsiz
Description-en: No GitHub link
"""


def test_github_adi_yalniz_gecerli_depo():
    assert kt.github_adi("see https://GitHub.com/Tmux/Tmux.git#x") == "tmux/tmux"
    assert kt.github_adi("https://github.com/sponsors/biri") is None
    assert kt.github_adi("https://github.com/a/.git") is None
    assert kt.github_adi("https://github.com/../..") is None  # yol kaçışı depo adı olmaz
    assert kt.github_adi(None) is None
    assert kt.github_adi(42) is None


def test_debian_ikilisi_yalniz_baglantiyla_iki_depoya_dusen_ikili_duser():
    ikili = kt.ikili_depolari(SOURCES)
    assert ikili == {"ortak-bin": "baska/ortak"}  # tmux iki depoya düştü, adsız/sahte bağlantısız
    tarifler = list(kt.debian_tarifleri(CEVIRI, ikili))
    assert tarifler == [("baska/ortak", "Common helper\nLong line one.\nLong line two.")]


def test_tldr_baglanti_once_yoksa_tek_anlamli_ad():
    sayfa = "# fzf\n\n> Fuzzy finder.\n> More information: <https://github.com/junegunn/fzf>.\n\n"
    sayfa += "- Start fzf on all files:\n\n`fzf`\n"
    bag, metin = kt.tldr_sayfasi(sayfa)
    assert bag == "junegunn/fzf" and metin.splitlines() == [
        "Fuzzy finder.",
        "Start fzf on all files",
    ]
    debian, brew = {"fzf": "a/fzf", "jq": "jqlang/jq"}, {"fzf": "b/fzf", "jq": "jqlang/jq"}
    assert kt.tldr_deposu("fzf", bag, [debian, brew]) == "junegunn/fzf"
    assert kt.tldr_deposu("fzf", None, [debian, brew]) is None  # iki anlamlı: tahmin yok
    assert kt.tldr_deposu("jq", None, [debian, brew]) == "jqlang/jq"
    assert kt.tldr_deposu("yok", None, [debian, brew]) is None


def test_awesome_maddesi_parcalari_bicim_disi_duser():
    madde = {
        "name": "fzf",
        "description": "A command-line fuzzy finder",
        "category": "Search",
        "sub_category": None,
        "project": {
            "url": "https://example.org/fzf",
            "repository": {"html_url": "https://github.com/junegunn/fzf"},
            "categories": ["Search", "Shell", 7],
            "sub_categories": "bozuk",
        },
    }
    depo, parcalar = kt.awesome_parcalari(madde)
    assert depo == "junegunn/fzf"
    assert parcalar == ["fzf", "A command-line fuzzy finder", "Search", "Shell"]
    assert kt.awesome_parcalari({"project": {"url": "https://example.org"}}) == (None, [])
    assert kt.awesome_parcalari(["liste"]) == (None, [])
    assert kt.awesome_parcalari({"project": "metin"}) == (None, [])


def _islemci_suresi(satir: int) -> float:
    metin = "Package: x\nDescription-en: kisa\n" + " satir satir satir\n" * satir
    basla = time.process_time()
    (p,) = kt.paragraflar(metin)
    assert p["Description-en"].count("\n") == satir
    return time.process_time() - basla


def test_paragraf_devam_satirlari_dogrusal():
    """İkinci dereceden birleştirmede 10 kat satır ≈ 100 kat süre; doğrusalda ≈ 10 kat. Duvar
    saati yerine işlemci süresi ve iki boyun oranı: yük altında (yanda koşu) düşmez."""
    kucuk = min(_islemci_suresi(20_000) for _ in range(3))
    assert _islemci_suresi(200_000) < 30 * kucuk + 0.05
