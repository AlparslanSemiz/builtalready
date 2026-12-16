"""Kaynak dizini indirme: bütçe ve 429 (bir kez durunca istek gitmez), sayfalama, parça bölme
(Markdown sayfası, ağaçtaki koleksiyon ve konu, aile); kurucu bitmiş parçayı atlar, alınamayanı
not eder, kaldığı yerden sürer. Ağ sahte."""

import contextlib
import json

import pytest

from omurga.kesif import kaynak_indir as ki
from omurga.kesif import kaynak_kur as kur
from omurga.kesif._dis import Taranamadi


def _beklemesiz(monkeypatch):
    monkeypatch.setattr(ki, "uyu", lambda _: None)


def test_butce_429_da_durur_ve_bir_daha_istek_gitmez(monkeypatch):
    _beklemesiz(monkeypatch)
    istekler = []

    def getir(url, *_):
        istekler.append(url)
        raise Taranamadi("HTTP 429")

    monkeypatch.setattr(ki, "getir", getir)
    butce = ki.Butce(5)
    for _ in range(2):
        with pytest.raises(ki.Durdu, match="429"):
            butce.json("https://e.example/x")
    assert len(istekler) == 1
    with pytest.raises(ki.Durdu, match="bütçe"):
        ki.Butce(0).json("https://e.example/x")


def test_liste_readmeden_ve_secim_ecosystemsten(monkeypatch):
    _beklemesiz(monkeypatch)
    monkeypatch.setattr(
        ki, "github", lambda yol, ham: "# L\n## Backup\n- [R](https://r.example) - r\n"
    )
    monkeypatch.setattr(ki, "getir", lambda url, *_: json.dumps(
        [{"url": "https://github.com/a/l"}, {"url": "https://x/../.."}, "bozuk"]))  # fmt: skip
    assert ki.liste("a/l")[0].bolum_adres == "https://github.com/a/l#backup"
    butce = ki.Butce(50)
    assert ki.eco_secim(butce, 100, 100) == ["a/l"] and butce.sayac == 2


def test_parcalar_markdown_agac_ve_aile(monkeypatch):
    _beklemesiz(monkeypatch)
    monkeypatch.setattr(ki, "ham", lambda depo, yol: {
        "docs/dev.md": "# ► Dev\n- [T](https://t.example) - tool\n",
        "README.md": "[x](https://github.com/o/best-of-py) [y](https://github.com/o/other)",
        "collections/l/index.md": "---\nitems:\n - a/b\ndisplay_name: L\n---\n",
        "topics/go/index.md": "---\ndisplay_name: Go\n---\n"}[yol])  # fmt: skip
    monkeypatch.setattr(
        ki, "agac", lambda depo, kalip: ["collections/l/index.md", "topics/go/index.md"]
    )
    md = ki.parcalar({"ad": "f", "bicim": "markdown", "depo": "f/e", "adres": "https://f/",
                      "dosyalar": ["dev"], "dislanan": "(?i)x"}, ki.Butce(0))  # fmt: skip
    assert [(p.anahtar, [s.bolum for s in p.oku()]) for p in md] == [("f:dev", ["Dev"])]
    kol = ki.parcalar({"ad": "e", "bicim": "koleksiyon", "depo": "g/e", "adres": "https://c",
                       "kalip": r"collections/([^/]+)/index\.md",
                       "sayfa": "https://c/{}"}, ki.Butce(0))  # fmt: skip
    assert [(p.anahtar, p.oku()[0].bolum_adres) for p in kol] == [("e:l", "https://c/l")]
    konu = ki.parcalar({"ad": "k", "bicim": "konu", "depo": "g/e", "adres": "https://t",
                        "kalip": r"topics/([^/]+)/index\.md"}, ki.Butce(0))  # fmt: skip
    assert konu[0].oku()[0].adres == "https://github.com/topics/go"
    aile = ki.parcalar({"ad": "o/best-of", "bicim": "awesome-aile", "desen": "best-of-"},
                       ki.Butce(0))  # fmt: skip
    assert [p.hub for p in aile] == ["o/best-of-py"]


def test_topla_atlar_not_eder_ve_surer(monkeypatch, tmp_path):
    cagrilan = []

    def oku(ad):
        cagrilan.append(ad)
        if ad == "kotu":
            raise Taranamadi("HTTP 404")
        return [ki.ko.Satir("B", "https://h#b", ad, f"https://{ad}.example", "")]

    parcalar = [ki.Parca(ad, "h", "https://h", lambda a=ad: oku(a)) for ad in ("a", "kotu", "c")]
    monkeypatch.setattr(ki, "parcalar", lambda hub, butce: parcalar)
    yol = tmp_path / "d.db"
    hub = {"ad": "h", "lisans": ""}
    with contextlib.closing(kur.ac(yol)) as b:
        assert kur.topla(b, hub, ki.Butce(0), yol)[0].startswith("kotu: ")
        assert kur.topla(b, hub, ki.Butce(0), yol)  # alınamayan yeniden denenir
        assert cagrilan == ["a", "kotu", "c", "kotu"]
        monkeypatch.setattr(kur, "BOYUT_AZAMI", 0)
        b.execute("DELETE FROM bitti WHERE parca = 'c'")
        with pytest.raises(ki.Durdu, match="MB"):
            kur.topla(b, hub, ki.Butce(0), yol)
