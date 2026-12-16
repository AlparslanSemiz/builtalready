"""Yenilik taraması: eleme, sıralama, `[[yazilan]]` eşleşmesi ve komut (ağsız; kaynaklar ve
GraphQL sahte)."""

import json
from datetime import UTC, date, datetime

import pytest

from omurga.kesif import yenilik as yn
from omurga.kesif import yenilik_kaynak as yk
from omurga.kesif import yenilik_suz as ys

BUGUN = date(2026, 12, 16)


def _dugum(ad: str, **ek) -> dict:
    temel = {
        "nameWithOwner": ad,
        "description": "Small fast tool for terminal sessions",
        "stargazerCount": 500,
        "pushedAt": "2026-12-15T00:00:00Z",
        "createdAt": "2026-12-01T00:00:00Z",
        "isArchived": False,
        "isFork": False,
        "licenseInfo": {"spdxId": "MIT"},
        "primaryLanguage": {"name": "Go"},
        "repositoryTopics": {"nodes": [{"topic": {"name": "cli"}}]},
        "releases": {"totalCount": 3},
        "forkCount": 40,
    }
    return temel | ek


def _aday(ad: str = "o/r", kaynak: tuple = ("trending",), **ek) -> dict:
    return ys.aday(_dugum(ad, **ek)) | {"kaynak": list(kaynak)}


@pytest.mark.parametrize(
    ("ek", "neden"),
    [
        ({"isFork": True}, "çatal"),
        ({"isArchived": True}, "arşivli"),
        ({"description": " "}, "açıklamasız"),
        ({"licenseInfo": None}, "lisanssız"),
        ({"description": "A curated list of parsers"}, "liste/ders deposu"),
        ({"repositoryTopics": {"nodes": [{"topic": {"name": "tutorial"}}]}}, "liste/ders deposu"),
        ({"nameWithOwner": "o/Awesome-go"}, "liste/ders deposu"),
        ({"stargazerCount": 9000, "releases": {"totalCount": 0}, "forkCount": 10}, "şişirilmiş"),
        ({"stargazerCount": 9000, "repositoryTopics": {"nodes": []}, "forkCount": 1}, "şişirilmiş"),
        ({"stargazerCount": 9000, "repositoryTopics": {"nodes": []}, "forkCount": 400}, None),
        (
            {
                "stargazerCount": 9000,
                "releases": {"totalCount": 0},
                "forkCount": 10,
                "createdAt": "2026-01-01T00:00:00Z",
            },
            None,
        ),
        ({"stargazerCount": 1400, "releases": {"totalCount": 0}, "forkCount": 1}, None),
        ({"licenseInfo": {"spdxId": "NOASSERTION"}}, None),
        (
            {
                "stargazerCount": 50000,
                "releases": {"totalCount": 0},
                "forkCount": 1,
                "createdAt": "2026-05-01T00:00:00Z",
            },
            None,
        ),
    ],
)
def test_eleme_nedeni(ek, neden):
    bulunan = ys.neden(ys.aday(_dugum(ek.pop("nameWithOwner", "o/r"), **ek)), BUGUN)
    assert bulunan == neden or (neden and bulunan and bulunan.startswith(neden))


def test_aday_baglantisi_yalniz_dogrulanmis_addan():
    assert _aday(url="javascript:x")["link"] == "https://github.com/o/r"
    with pytest.raises(ValueError, match="biçim dışı"):
        ys.aday(_dugum("../x"))


def test_sira_yildizla_degil_kaynak_icerik_yenilik_guncellik():
    sirali = ys.sirala(
        [
            _aday(
                "eski/dev", stargazerCount=90000, forkCount=5000, createdAt="2020-01-01T00:00:00Z"
            ),
            _aday("bayat/itme", pushedAt="2026-01-01T00:00:00Z"),
            _aday("zayif/icerik", description="x", repositoryTopics=None, primaryLanguage=None),
            _aday(
                "zayif/kalite",
                licenseInfo={"spdxId": "NOASSERTION"},
                releases={"totalCount": 0},
                forkCount=0,
            ),
            _aday("yeni/iyi"),
            _aday("iki/kaynak", ("trending", "show-hn"), stargazerCount=10),
        ],
        BUGUN,
    )
    assert [a["ad"] for a in sirali][:2] == ["iki/kaynak", "yeni/iyi"]
    assert {a["ad"] for a in sirali[2:]} == {
        "eski/dev",
        "bayat/itme",
        "zayif/icerik",
        "zayif/kalite",
    }
    assert all(a["puan"] < sirali[1]["puan"] for a in sirali[2:])


def test_bilinmeyen_lisans_kaliteyi_dusurur():
    acik = ys.puan(_aday(), 1, BUGUN)
    assert ys.puan(_aday(licenseInfo={"spdxId": "NOASSERTION"}), 1, BUGUN) < acik


def test_yazilan_sorgusunun_butun_terimleri_ve_tek_terimde_ad():
    adaylar = [
        _aday("a/logcut", description="fast log parsing"),
        _aday("b/other", description="log tool"),
        _aday("c/x", description="pyinfra x"),
    ]
    yazilan = [{"ad": "gunluk", "aranan": ["log parser", "pyinfra", "zzz"]}]
    sozluk = {"dolgu": [], "diller": {}, "es_anlam": {}}
    bulunan = ys.ilgilendiren(adaylar, yazilan, sozluk)
    assert [(b["ad"], b["sorgu"]) for b in bulunan] == [("a/logcut", "log parser")]
    assert bulunan[0]["link"] == "https://github.com/a/logcut"


def _sabit(okunan):
    return lambda *_: okunan


@pytest.fixture
def sahte(monkeypatch):
    """İki kaynak (biri düşer), GraphQL sahtesi: `x/eski` yeni ada taşınmış, `y/yok` GitHub'da yok,
    `z/olcmez` ölçülemedi; yazilan kaydı sabit."""
    okunan = {
        "trending": yk.Okunan(5, ["a/iyi", "x/eski", "y/yok", "z/olcmez", "l/lisanssiz"], []),
        "show-hn": yk.Okunan(
            2,
            ["X/yeni"],
            [
                {"ad": "gitlab.com/g/p", "link": "https://gitlab.com/g/p", "aciklama": "araç"},
                {"ad": "a]b", "link": "", "aciklama": ""},
            ],
        ),
    }
    kaynaklar = {ad: _sabit(o) for ad, o in okunan.items()}

    def dus(*_):
        raise yk.Taranamadi("HTTP 503")

    monkeypatch.setattr(yn, "KAYNAKLAR", kaynaklar | {"console.dev": dus})
    dugumler = {
        "a/iyi": _dugum("a/iyi", description="fast log parser [tık](javascript:x)"),
        "x/eski": _dugum("X/yeni"),
        "x/yeni": _dugum("X/yeni"),
        "y/yok": None,
        "l/lisanssiz": _dugum("l/lisanssiz", licenseInfo=None),
    }
    monkeypatch.setattr(
        yn,
        "olc",
        lambda adlar: {a.lower(): dugumler[a.lower()] for a in adlar if a.lower() in dugumler},
    )
    monkeypatch.setattr(
        yn.kaynaklar, "yukle", lambda: {"yazilan": [{"ad": "gunluk", "aranan": ["log parser"]}]}
    )


def test_tara_birlestirir_eler_ilgilendireni_bulur_gorulen_yazar(sahte):
    s = yn.tara(7, datetime(2026, 12, 16, tzinfo=UTC))
    assert [(a["ad"], a["kaynak"]) for a in s["en_iyi"]] == [
        ("X/yeni", ["show-hn", "trending"]),
        ("a/iyi", ["trending"]),
    ]
    assert s["elenen"] == {"GitHub'da yok": 1, "lisanssız": 1}
    assert s["kaynaklar"]["trending"]["elenen"] == 2 and s["olculemedi"] == 1
    assert s["kaynaklar"]["console.dev"] == {
        "girdi": 0,
        "depo": 0,
        "elenen": 0,
        "dustu": True,
        "not": "HTTP 503",
    }
    assert [i["ad"] for i in s["ilgilendiren"]] == ["a/iyi"]
    assert json.loads(yn.gorulen_yolu().read_text())["gorulen"] == {
        "a/iyi": "2026-12-16",
        "x/yeni": "2026-12-16",
    }
    ikinci = yn.tara(7, datetime(2026, 12, 17, tzinfo=UTC))
    assert (ikinci["en_iyi"], ikinci["daha_once_gosterilen"]) == ([], 2)


def test_bozuk_gorulen_kaydi_yok_sayilir_eskisi_budanir(sahte):
    yn.gorulen_yolu().parent.mkdir(parents=True)
    yn.gorulen_yolu().write_text("{bozuk")
    assert yn.tara(7, datetime(2026, 12, 16, tzinfo=UTC))["notlar"] == [
        "görülen kaydı bozuk, yok sayıldı"
    ]
    yn.gorulen_yolu().write_text(json.dumps({"gorulen": {"a/iyi": "2024-01-01"}}))
    s = yn.tara(7, datetime(2026, 12, 16, tzinfo=UTC))
    assert len(s["en_iyi"]) == 2
    assert "2024-01-01" not in yn.gorulen_yolu().read_text()


def test_komut_markdown_kacisli_cikis_dosyasi_ve_eksik_kodu(sahte, tmp_path, capsys):
    dosya = tmp_path / "rapor.md"
    with pytest.raises(SystemExit) as cikis:
        yn.main(["--cikis", str(dosya)])
    metin = dosya.read_text()
    assert cikis.value.code == 3 and capsys.readouterr().out == ""
    assert "[X/yeni](https://github.com/X/yeni)" in metin and "\\[tık\\]\\(javascript:x\\)" in metin
    assert "| console.dev | 0 | 0 | 0 | düştü: HTTP 503 |" in metin
    assert "bunu biz yazmıştık" in metin and "a\\]b" in metin


def test_komut_json_ve_hepsi_duserse_kod_1(monkeypatch, capsys):
    def dus(*_):
        raise yk.Taranamadi("HTTP 503")

    monkeypatch.setattr(yn, "KAYNAKLAR", {"a": dus, "b": dus})
    monkeypatch.setattr(yn.kaynaklar, "yukle", lambda: {"yazilan": []})
    with pytest.raises(SystemExit) as cikis:
        yn.main(["--json", "--gun", "3"])
    assert cikis.value.code == 1
    assert json.loads(capsys.readouterr().out)["gun"] == 3


def test_olc_parca_parca_dusen_istek_olculemedi_null_yok(monkeypatch):
    istekler = []

    def graphql(sorgu: str) -> dict:
        istekler.append(sorgu)
        return {} if len(istekler) == 2 else {"r0": {"nameWithOwner": "a/0"}, "r1": None}

    monkeypatch.setattr(yn.toplu, "_graphql", graphql)
    monkeypatch.setattr(yn.ag, "kurulu", lambda: True)
    adlar = [f"A/{i}" for i in range(yn.PARCA + 1)]
    olcu = yn.olc(adlar)
    assert len(istekler) == 2 and "forkCount" in istekler[0] and '"A"' in istekler[0]
    assert f'name: "{yn.PARCA}"' not in istekler[0]
    assert (olcu["a/0"], olcu["a/1"], f"a/{yn.PARCA}" in olcu) == (
        {"nameWithOwner": "a/0"},
        None,
        False,
    )
    monkeypatch.setattr(yn.ag, "kurulu", lambda: False)
    assert yn.olc(adlar) == {}
