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


def test_dil_kosulu_github_dilinden():
    amac = kam.bos() | {"dil": {"deger": "Go", "kaynak": "girdi"}}
    kosul = kam.kosullar(amac)
    aday = {"ad": "o/a", "aciklama": "written in Go code", "dil": "Rust", "readme_hakem": ""}
    sahte = [{"c": 1, "s": "met", "q": "written in Go code"}]  # alıntı dil kararını veremez
    assert kh.dogrulanan(aday, kosul, sahte) == {1: "violated"}
    assert kh.dogrulanan(aday | {"dil": "go"}, kosul, []) == {1: "met"}
    assert kh.dogrulanan(aday | {"dil": "?"}, kosul, sahte) == {1: "unknown"}
