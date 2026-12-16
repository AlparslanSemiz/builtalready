"""Kanıt kuralı (saf): alıntı yalnız açıklama ve README'de, sözcük sınırında; en az 3 sözcük ya da
15 harf; üç noktalı parçalar en az 2 sözcük ve sırayla; olumsuzlanmış geçiş kanıt değil; dil
koşulu GitHub dilinden."""

import pytest

from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import hukum, kanit

README = (
    "No Docker required. It doesn't need Node at all. Sends alerts to Matrix rooms and "
    "email, written for small teams."
)
DIZI = kanit.metin("A self-hosted uptime monitor.", README)


def test_uzunluk_ve_sozcuk_siniri():
    assert not kanit.gecerli("sta", DIZI)  # sözcük parçası, kısa
    assert not kanit.gecerli("uptime monitor", DIZI)  # 2 sözcük, 13 harf
    assert kanit.gecerli("self-hosted uptime monitor", DIZI)
    assert kanit.gecerli("Sends alerts to", DIZI)
    assert not kanit.gecerli("Matrix rooms", DIZI)  # 2 sözcük, 11 harf
    assert not kanit.gecerli("trix rooms and", DIZI)  # sözcük ortasından başlıyor
    tek = kanit.metin("", "a notificationsystem, notification system")
    assert not kanit.gecerli("notificationsystem", tek)  # tek sözcük, uzunluğu ne olursa olsun
    assert kanit.gecerli("notification system", tek)  # iki sözcük, 18 harf


def test_uc_nokta_parcalari_sirayla_ve_en_az_iki_sozcuk():
    assert kanit.gecerli("Sends alerts ... small teams", DIZI)
    assert not kanit.gecerli("small teams ... Sends alerts", DIZI)  # sıra ters
    assert not kanit.gecerli("Sends alerts to ... teams", DIZI)  # parça tek sözcük


def test_olumsuzlanmis_gecis_kanit_degil_olumsuzlugu_iceren_alinti_kanit():
    assert not kanit.gecerli("Docker required", DIZI) and not kanit.gecerli(
        "Docker required.", DIZI
    )
    assert kanit.gecerli("No Docker required", DIZI)
    assert not kanit.gecerli("need Node at all", DIZI)  # doesn't → not
    assert kanit.gecerli("doesn't need Node", DIZI)


AMAC = kam.bos() | {"is": "Monitor uptime of HTTP endpoints",
                    "must": [{"metin": "sends notifications to Matrix", "kaynak": "girdi"}],
                    "must_not": [{"metin": "requires Docker", "kaynak": "girdi"}]}  # fmt: skip
KOSUL = [kh.is_kosulu(AMAC, "x", is_varsayim=False), *kam.kosullar(AMAC)]  # C1 iş, C2 must, C3 yok


def _yon(readme, c, s, q, *, ad="o/x"):
    aday = {"ad": ad, "aciklama": "", "readme_hakem": readme}
    return kh.dogrulanan(aday, KOSUL, [{"c": c, "s": s, "q": q}])[c]


def test_alintinin_yonu_tablodan():
    """Denetim bulgusu: "Docker is not required" ihlal, "Does not support Matrix" karşılandı
    sayılıyordu; yön kuralı `kanit.yonlu`."""
    yok = "Docker is not required. It does not support Matrix rooms."
    assert _yon(yok, 3, "violated", "Docker is not required") == "unknown"
    assert _yon(yok, 3, "met", "Docker is not required") == "met"
    assert _yon(yok, 2, "met", "does not support Matrix") == "unknown"
    assert _yon(yok, 2, "violated", "does not support Matrix") == "violated"
    var = "Sends notifications to Matrix rooms. The server requires Docker to run."
    assert _yon(var, 2, "met", "Sends notifications to Matrix") == "met"
    assert _yon(var, 3, "violated", "server requires Docker") == "violated"
    assert _yon(var, 3, "met", "server requires Docker") == "unknown"  # olumsuzluk yok
    assert _yon(var, 2, "violated", "Sends notifications to Matrix") == "unknown"


def test_ilgisiz_alinti_rakibi_eletemez():
    """Kötü niyetli README hakeme rakibin metninden ilgisiz sözcüklerle "violated" dedirtse de
    koşulun anlamlı sözcüğü (≥ 4 harf, kök toleranslı) alıntıda yoksa bilinmiyor kalır."""
    rakip = "Fast and portable uptime monitor. Not tested on Windows."
    assert _yon(rakip, 3, "violated", "Fast and portable") == "unknown"
    assert _yon(rakip, 2, "violated", "Not tested on Windows") == "unknown"
    assert _yon("Needs a Docker host.", 3, "violated", "Needs a Docker host") == "violated"
    assert _yon("Notification to Matrix is not possible.", 2, "violated",
                "Notification to Matrix is not possible") == "violated"  # fmt: skip
    kok = "A dockerized host is mandatory."  # Docker ~ dockerized (kök toleransı)
    assert _yon(kok, 3, "violated", "dockerized host is mandatory") == "violated"
    yalniz_yuklem = "A container runtime is required."  # "required" ortak, Docker anılmıyor
    assert _yon(yalniz_yuklem, 3, "violated", "container runtime is required") == "unknown"
    dolgu = {"tur": "must_not", "metin": "integration with Slack"}  # "with" anlamlı değil
    dizi = kanit.metin("", "It plays well with others.")
    assert not kanit.yonlu(dolgu, {"s": "violated", "q": "plays well with others"}, dizi, "o/x")


def test_is_ihlali_elemez_yalniz_geriletir():
    durum = {1: "violated", 2: "unknown", 3: "unknown"}
    assert kh.etiket(KOSUL, durum)[0] == "varsayim_ihlal"
    assert not kanit.eler("is") and kanit.eler("must") and kanit.eler("must_not")
    assert _yon("It is a static site generator.", 1, "violated", "a static site generator") == (
        "violated")  # fmt: skip


def test_olumsuzluk_listesi_ve_penceresi():
    assert _yon("It never really requires Docker at all.", 3, "violated",
                "requires Docker at all") == "unknown"  # olumsuzluk 2 sözcük önde  # fmt: skip
    assert _yon("Runs without the Docker daemon.", 3, "violated", "the Docker daemon") == "unknown"
    assert _yon("No longer requires Docker.", 3, "violated", "requires Docker") == "unknown"
    assert _yon("A Docker-free single binary.", 3, "met", "Docker-free single binary") == "met"
    assert _yon("A Docker-free single binary.", 3, "violated", "Docker-free single binary") == (
        "unknown")  # fmt: skip
    assert _yon("Free of any Docker daemon.", 3, "met", "Free of any Docker") == "met"
    for olumsuz in ("Neither Docker nor Podman required", "None of Docker is required"):
        assert _yon(olumsuz + ".", 3, "met", olumsuz) == "met"
    ikisi = "Not only Slack but also Matrix rooms get notifications."
    assert _yon(ikisi, 2, "met", "Not only Slack but also Matrix rooms") == "met"
    assert _yon("Docker kurulumu gerektirmez.", 3, "met", "Docker kurulumu gerektirmez") == "met"
    assert _yon("Matrix bildirimi desteklemez.", 2, "violated", "Matrix bildirimi desteklemez") == (
        "violated")  # fmt: skip
    assert _yon("Docker olmadan çalışır.", 3, "met", "Docker olmadan çalışır") == "met"


def test_yalniz_ad_basligi_ve_cjk():
    baslik = "uptime kuma monitor. A tool that sends alerts."
    assert _yon(baslik, 1, "met", "uptime kuma monitor", ad="louislam/uptime-kuma-monitor") == (
        "unknown")  # fmt: skip
    cjk = "本工具支持Matrix通知和邮件。"
    assert _yon(cjk, 2, "met", "支持Matrix通知") == "met"  # kelime sınırı aranmaz
    assert _yon(cjk, 2, "met", "支持M") == "unknown"  # 6 harften kısa
    assert _yon(cjk, 2, "met", "支持Slack通知") == "unknown"


def test_ad_ve_konu_kanit_degil_aciklama_readme_sinirini_asamaz():
    aday = {"ad": "o/uptime-monitor-tool", "aciklama": "a tool", "konular": ["uptime", "monitor"],
            "dil": "Go", "readme_hakem": "hello world"}  # fmt: skip
    kosul = [{"tur": "is", "metin": "uptime monitor", "kaynak": "girdi"}]
    assert kh.dogrulanan(aday, kosul, [{"c": 1, "s": "met", "q": "uptime monitor tool"}]) == {
        1: "unknown"}  # fmt: skip
    assert not kanit.gecerli("a tool hello world", kanit.metin("a tool", "hello world"))


def test_dil_kosulu_github_dilinden_yalniz_met_takma_adlar_eslenir():
    """Denetim bulgusu: Rust'la yazılmış Python linter'ı (ruff) dil kuralıyla eleniyordu. GitHub'ın
    `language` alanı yalnız "met" kanıtıdır; uyuşmazlık "unknown" kalır, elemez."""
    amac = kam.bos() | {"is": "Lint Python code", "dil": {"deger": "Python", "kaynak": "girdi"}}
    kosul = [kh.is_kosulu(amac, "x", is_varsayim=False), *kam.kosullar(amac)]
    ruff = {"ad": "astral-sh/ruff", "aciklama": "An extremely fast Python linter and code "
            "formatter, written in Rust.", "dil": "Rust", "readme_hakem": ""}  # fmt: skip
    sahte = [{"c": 1, "s": "met", "q": "An extremely fast Python linter"},
             {"c": 2, "s": "violated", "q": "formatter, written in Rust"}]  # fmt: skip
    durum = kh.dogrulanan(ruff, kosul, sahte)
    assert durum == {1: "met", 2: "unknown"} and kh.etiket(kosul, durum)[0] == "is_kanitli"
    assert kh.dogrulanan(ruff | {"dil": "python"}, kosul, sahte)[2] == "met"
    assert kh.dogrulanan(ruff | {"dil": "?"}, kosul, sahte)[2] == "unknown"
    for istenen, dil in (("Golang", "Go"), ("Node.js", "TypeScript"), ("javascript", "Node.js"),
                         ("Python", "Jupyter Notebook"), ("Bash", "Shell")):  # fmt: skip
        assert kanit.dil_durumu(istenen, dil) == "met", (istenen, dil)
    assert kanit.dil_durumu("Go", "Rust") == kanit.dil_durumu("Python", "Shell") == "unknown"


@pytest.mark.parametrize(
    ("alinti", "durum"),
    [("requires Go 1.22 or newer", "unknown"), ("requires Docker to run it", "violated")],
)
def test_istenmeyenin_kanidi_yasak_seyin_kendisini_anar(alinti, durum):
    """Ortak sözcük "requires" kanıt değildir: alıntı yasak şeyi (Docker) anmalı."""
    kosul = [{"tur": "must_not", "metin": "requires Docker", "kaynak": "girdi"}]
    aday = {"ad": "o/x", "aciklama": "", "konular": [], "dil": "Go",
            "readme_hakem": f"A monitor. It {alinti}."}  # fmt: skip
    assert kh.dogrulanan(aday, kosul, [{"c": 1, "s": "violated", "q": alinti}]) == {1: durum}


@pytest.mark.parametrize(
    ("metin", "tur", "lisans", "durum"),
    [
        ("AGPL licensed", "must_not", "AGPL-3.0", "violated"),
        ("AGPL licensed", "must_not", "MIT", "met"),
        ("GPL licensed", "must_not", "AGPL-3.0", "violated"),  # GPL istemeyen AGPL de istemez
        ("GPLv3", "must_not", "GPL-3.0", "violated"),
        ("permissive license usable in closed-source product", "must", "BSD-3-CLAUSE", "met"),
        ("permissive license usable in closed-source product", "must", "GPL-3.0", "violated"),
        ("not GPL licensed", "must", "GPL-3.0", "violated"),
        ("not GPL licensed", "must", "Apache-2.0", "met"),
        ("copyleft license", "must_not", "LGPL-2.1", "violated"),
        ("MIT license", "must", "MIT", "met"),
        ("AGPL licensed", "must_not", "NOASSERTION", None),  # bilinmeyen lisans: alıntı kuralı
        ("AGPL licensed", "must_not", "yok", None),
        ("works with Apache and nginx", "must", "MIT", None),  # sunucu adı, lisans değil
        ("transmits data", "must", "MIT", None),
    ],
)
def test_lisans_kosulu_github_lisansindan(metin, tur, lisans, durum):
    assert kanit.lisans_durumu(metin, tur, lisans) == durum


def test_lisans_kosulu_hakemin_sozunu_ezer_ve_eler():
    """Hakem README'den bulamasa da AGPL depo "AGPL olmasın" koşulunda elenir."""
    kosul = [{"tur": "is", "metin": "pdf text", "kaynak": "girdi"},
             {"tur": "must_not", "metin": "AGPL licensed", "kaynak": "girdi"}]  # fmt: skip
    aday = {"ad": "o/pdf", "aciklama": "PDF text extraction library.", "konular": [],
            "dil": "Python", "readme_hakem": "", "lisans": "AGPL-3.0"}  # fmt: skip
    denetim = [{"c": 1, "s": "met", "q": "PDF text extraction library"}]
    durum = kh.dogrulanan(aday, kosul, denetim)
    assert durum == {1: "met", 2: "violated"} and kh.etiket(kosul, durum)[0] == "elendi"


@pytest.mark.parametrize(
    ("metin", "dil", "konular", "durum"),
    [
        ("built with Electron", "TypeScript", ["electron", "macos"], "violated"),
        ("based on the Electron framework.", "JavaScript", ["electron"], "violated"),
        ("built with Electron", "Rust", ["tauri", "macos"], "unknown"),
        ("written in Python", "Python", ["typing"], "suspect"),  # pyright, ty: dil alanı yanıltır
        ("written in Python", "Rust", ["python", "typechecker"], "unknown"),  # Python'un aracı
        ("built with Node.js", "JavaScript", [], "suspect"),
        ("written in C++", "C", [], "unknown"),
        ("requires Docker", "Go", ["docker"], "unknown"),  # konu gerektirme demek değil
        ("cloud only", "Go", ["cloud"], "unknown"),
    ],
)
def test_yapim_dislamasi_github_konusu_eler_dili_suphelendirir(metin, dil, konular, durum):
    """Gerçek koşu (16.12): "Electron kullanmayan" aranırken Electron'lu uygulama birinciydi;
    README'si söylemiyor, konusu söylüyor. Dil alanı ise doğru araçları (pyright, ty) elerdi."""
    assert kanit.yapim_durumu(metin, dil, konular) == durum


def test_yapim_ihlali_adayi_eler():
    kosul = [{"tur": "is", "metin": "screen recorder", "kaynak": "girdi"},
             {"tur": "must_not", "metin": "built with Electron", "kaynak": "girdi"}]  # fmt: skip
    aday = {"ad": "o/kayit", "aciklama": "An open source screen recorder.", "dil": "TypeScript",
            "konular": ["electron"], "readme_hakem": ""}  # fmt: skip
    durum = kh.dogrulanan(aday, kosul, [{"c": 1, "s": "met", "q": "open source screen recorder"}])
    assert kh.etiket(kosul, durum)[0] == "elendi"


def test_supheli_dil_kullani_engeller_elemez_readme_kaniti_onceliklidir():
    kosul = [{"tur": "is", "metin": "type checker", "kaynak": "girdi"},
             {"tur": "must_not", "metin": "written in Python", "kaynak": "girdi"}]  # fmt: skip
    aday = {"ad": "o/tip", "aciklama": "A fast type checker.", "dil": "Python", "konular": [],
            "readme_hakem": "It is implemented in Rust, not written in Python."}  # fmt: skip
    is_ = {"c": 1, "s": "met", "q": "a fast type checker"}
    durum = kh.dogrulanan(aday, kosul, [is_])
    assert durum[2] == kanit.SUPHELI and kh.etiket(kosul, durum)[0] == "is_kanitli"
    ay = hukum.ayrinti("o/tip", kosul, durum)
    assert ay["dogrula"] == ["written in Python (GitHub dili öyle diyor; istenmiyordu)"]
    durum = kh.dogrulanan(aday, kosul, [is_, {"c": 2, "s": "met", "q": "not written in Python"}])
    assert durum[2] == "met" and kh.etiket(kosul, durum)[0] == "uygun"


@pytest.mark.parametrize(
    ("metin", "tur", "lisans", "durum"),
    [
        ("open source", "must", "MIT", "met"),  # README demese de (umami, gerçek koşu 16.12)
        ("open-source", "must", "AGPL-3.0", "met"),
        ("open source", "must", "NOASSERTION", None),
        ("open source", "must", "yok", None),
        ("proprietary software", "must_not", "Apache-2.0", "met"),
        ("closed-source", "must_not", "yok", None),
    ],
)
def test_acik_kaynak_kosulu_bilinen_lisansla_karsilanir(metin, tur, lisans, durum):
    assert kanit.lisans_durumu(metin, tur, lisans) == durum


@pytest.mark.parametrize(
    ("metin", "konular", "karsilar"),
    [
        ("runs on Linux", ["launcher", "linux", "qt"], True),
        ("Matrix notifications", ["matrix", "notification"], True),
        ("Matrix notifications", ["matrix"], False),  # yarısı yetmez
        ("single binary", ["golang"], False),
        ("uses it", ["uses"], False),  # anlamlı sözcük yok
    ],
)
def test_zorunlu_kosul_github_konusundan_karsilanir(metin, konular, karsilar):
    assert kanit.konu_karsilar(metin, konular) is karsilar


def test_konu_kaniti_is_icin_gecmez_ihlali_ezmez():
    kosul = [{"tur": "is", "metin": "linux launcher", "kaynak": "girdi"},
             {"tur": "must", "metin": "runs on Linux", "kaynak": "girdi"}]  # fmt: skip
    aday = {"ad": "o/x", "aciklama": "Not available on Linux.", "dil": "C++",
            "konular": ["linux", "launcher"], "readme_hakem": ""}  # fmt: skip
    assert kh.dogrulanan(aday, kosul, []) == {1: "unknown", 2: "met"}
    ihlal = [{"c": 2, "s": "violated", "q": "not available on linux"}]
    assert kh.dogrulanan(aday, kosul, ihlal)[2] == "violated"


@pytest.mark.parametrize(
    ("k", "durum", "alinti", "kanit_mi"),
    [  # gerçek koşunun (kilitli L1, 16.12) reddettiği doğru alıntılar ve karşı örnekleri
        (("is", "web analytics"), "met", "self-hostable, cookie-free website analytics", True),
        (
            ("is", "web analytics"),
            "met",
            "web analytics without relying on external services",
            True,
        ),
        (("must", "cookieless tracking"), "met", "No cookies", True),
        (("must", "cookieless tracking"), "met", "It works without cookies", True),
        (("must", "cookieless tracking"), "met", "uses cookies to track visitors", False),
        (("must", "cookieless tracking"), "violated", "uses cookies to track visitors", True),
        (("must", "privacy-friendly"), "met", "privacy-friendly, and cookie-free analytics", True),
        (("must_not", "requires cookies"), "met", "completely cookie free", True),
        (("must_not", "requires cookies"), "violated", "completely cookie free", False),
        (("must_not", "no offline mode"), "violated", "has no offline mode", True),
        (("must", "runs on Linux"), "met", "not available on Linux yet", False),
        (("must", "Plugin support"), "met", "Extensible", False),  # tek sözcük
        (("is", "uptime monitor"), "met", "a tool", False),  # kısa, koşulu anmıyor
    ],
)
def test_olumsuzluk_ait_oldugu_sozcuge_gore(k, durum, alinti, kanit_mi):
    dizi = kanit.metin("", f"Intro text here. {alinti}. And more.")
    kosul = {"tur": k[0], "metin": k[1], "kaynak": "girdi"}
    assert kanit.yonlu(kosul, {"s": durum, "q": alinti}, dizi, "o/x") is kanit_mi


def test_is_tek_konudan_kanitlanir_dagilmis_konulardan_degil():
    assert kanit.is_konusu("static site generation", ["go", "static-site-generator"])  # hugo
    assert not kanit.is_konusu("static site generation", ["static", "site", "generator"])
    assert not kanit.is_konusu("monitoring", ["monitoring"])  # tek sözcük fazla genel


def test_is_alintisi_eksik_kopyalansa_da_sozcukleri_metindeyse_kanitli():
    """umami (gerçek koşu): hakem "met" dedi, alıntıyı birebir kopyalamadı."""
    kosul = [{"tur": "is", "metin": "self-hosted web analytics", "kaynak": "girdi"},
             {"tur": "must", "metin": "self-hosted web analytics", "kaynak": "girdi"}]  # fmt: skip
    aday = {"ad": "o/x", "aciklama": "Web and product analytics platform.", "konular": [],
            "dil": "", "readme_hakem": "Self-hosted on your server, or in the cloud."}  # fmt: skip
    denetim = [{"c": c, "s": "met", "q": "self-hosted or in the cloud"} for c in (1, 2)]
    assert kh.dogrulanan(aday, kosul, denetim) == {1: "met", 2: "unknown"}  # yalnız iş
    assert kh.dogrulanan(aday, kosul, []) == {1: "unknown", 2: "unknown"}  # hakem demediyse yok
    yok = aday | {"readme_hakem": "It is not self-hosted."}
    assert kh.dogrulanan(yok, kosul, denetim)[1] == "unknown"


def test_olumsuzluk_virgulu_asmaz_alintinin_onunde_de():
    d = kanit.metin("", "No cookies, self-hosted or in the cloud. No Docker required.")
    assert kanit.gecerli("self-hosted or in the cloud", d)
    assert not kanit.gecerli("Docker required", d, kosullu=True)
