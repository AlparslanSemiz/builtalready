"""İhtiyaç koşulları (saf): dışlanan sözcük ve olumsuz işaret aramadan çıkar."""

from omurga.kesif.kurallar import kosul


def test_dislanan_ve_olumsuz_isaret_metinden_cikar():
    assert kosul.dislamasiz("static site generator without Node.js", ["Node.js"]) == (
        "static site generator"
    )
    assert kosul.dislamasiz("Docker'sız çalışan, Docker kullanmadan kurulan", ["Docker"]) == (
        "çalışan kurulan"
    )
    assert kosul.dislamasiz("no change without exclusions", []) == "no change without exclusions"


def test_temiz_sorgular_bos_ve_tekrar_duser():
    sorgular = ["nodejs linter", "node", "markdown linter", "linter node"]
    assert kosul.temiz_sorgular(sorgular, ["node.js"]) == ["linter", "markdown linter"]


def test_turkce_kapisi_harf_islev_sozcugu_ek():
    for metin in ("pdf birleştirme", "markdown linter ve formatter", "dosyalari esitleyen",
                  "resim kucultmek icin"):  # fmt: skip
        assert kosul.turkce_mi(metin), metin
    for metin in ("reverse proxy", "markdown linter", "terminal multiplexer session recorder",
                  "golden file testing", "hidden files finder"):  # fmt: skip
        assert not kosul.turkce_mi(metin), metin


def test_olumsuz_kosul_isareti():
    for metin in ("linter without node", "no-docker? no docker", "dependency-free parser",
                  "Docker'sız", "bağımlılıksız kurulum", "node olmasın"):  # fmt: skip
        assert kosul.kosullu_mu(metin), metin
    assert not kosul.kosullu_mu("notebook viewer") and not kosul.kosullu_mu("annotation tool")
