"""Kanıt kuralı (saf): alıntı yalnız açıklama ve README'de, sözcük sınırında; en az 3 sözcük ya da
15 harf; üç noktalı parçalar en az 2 sözcük ve sırayla; olumsuzlanmış geçiş kanıt değil; dil
koşulu GitHub dilinden."""

from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import kanit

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
    assert kanit.gecerli("notificationsystem", kanit.metin("", "a notificationsystem"))  # 18 harf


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
