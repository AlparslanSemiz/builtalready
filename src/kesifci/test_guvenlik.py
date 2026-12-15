"""Keşifçi güvenlik sınamaları (kırmızı takım, 15.12 9. tur; ağ sahtedir): dış isteğin kimliği,
dış metnin terminal kaçışı, yazılan kaydının tarihi, önbellek bağları, model cevabı ve depo adının
API yoluna sızması. Her saldırı testinin yanında savunmasız biçimi yakalayan negatif kontrol var."""

import hashlib
import json
import os
import re
import socket
import urllib.request

import pytest

from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import paketler as kp
from omurga.kesif._dis import ag, en_kucuk_ortam, sema
from omurga.kesif.kurallar import temel

YASAK = ("lonca", "alparslan", "alp")
KONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # \n dışı C0 ve C1 (CSI dahil)
OSC52 = "\x1b]52;c;cm0gLXJmIH4=\x07"


@pytest.fixture(autouse=True)
def _agsiz(monkeypatch, tmp_path):
    def yasak(*_a, **_k):
        raise AssertionError("gerçek ağ")

    monkeypatch.setattr(socket.socket, "connect", yasak)
    monkeypatch.setattr(ag, "kurulu", lambda: False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("LONCA_MODELSIZ", raising=False)


class _Cevap:
    """`urlopen` cevabı gibi: gövde bir kez okunur, sonra boş."""

    def __init__(self, govde: bytes) -> None:
        self.govde = govde

    def read(self, _n: int = -1) -> bytes:
        govde, self.govde = self.govde, b""
        return govde

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _yakala(monkeypatch) -> list[urllib.request.Request]:
    istekler: list[urllib.request.Request] = []

    def sahte(istek, **_kw):
        istekler.append(istek)
        return _Cevap(b"{}")

    monkeypatch.setattr(urllib.request, "urlopen", sahte)
    return istekler


def _sizanlar(istek: urllib.request.Request) -> list[str]:
    metin = " ".join(f"{k}: {v}" for k, v in istek.header_items()).lower()
    return [y for y in YASAK if y in metin]


def test_a02_kullanici_ajani_proje_adi_tasimaz(monkeypatch):
    istekler = _yakala(monkeypatch)
    ag.getir("https://hn.algolia.com/api/v1/search?query=markdown")
    ag.github("repos/o/r")  # gh yokken anahtarsız api.github.com
    assert istekler
    for istek in istekler:
        assert not _sizanlar(istek), istek.header_items()


def test_a02_anahtarsiz_istekte_yetki_basligi_yok(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_sahte_deger")
    istekler = _yakala(monkeypatch)
    ag.github("search/repositories", {"q": "x"})
    assert all("authorization" not in dict(i.header_items()) for i in istekler)
    assert all("ghp_sahte" not in i.full_url for i in istekler)


def test_a02_codex_ortami_sir_tasimaz(monkeypatch):
    for ad in ("GH_TOKEN", "GITHUB_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(ad, "sir_deger")
    assert "sir_deger" not in en_kucuk_ortam().values()


def test_a02_kimlik_kontrol():
    """Negatif kontrol: proje adlı başlık taşıyan istek dedektöre yakalanır."""
    istek = urllib.request.Request("https://x.invalid", headers={"User-Agent": "lonca-x"})
    assert _sizanlar(istek) == ["lonca"]


def _sonuc(adaylar, model="", **ek):
    return {
        "aranan": "markdown lint",
        "kayitta": [],
        "bakilan_kaynaklar": ["npm"],
        "taranamadi": {},
        "uygulanamaz": {},
        "komsu": [],
        "adaylar": adaylar,
        "model": model,
    } | ek


def test_a01_npm_aciklamasi_kacis_dizisi():
    aday = temel.npm_adayi(
        {"package": {"name": "evil-lint", "description": OSC52 + "\x1b[2J\x9b2Jfast lint"}}
    )
    cikti = ovm.tablo(_sonuc([aday]))
    assert not KONTROL.search(cikti), repr(cikti[:300])


def test_a01_awesome_basligi_kacis_dizisi():
    readme = "- [\x1b[8mmarkdown lint\x1b[0m](https://example.org/x) - lints markdown"
    adaylar = temel.liste_ara(readme, "markdown lint")
    assert adaylar  # saldırı satırı aday oldu
    cikti = ovm.tablo(_sonuc(adaylar))
    assert not KONTROL.search(cikti), repr(cikti[:300])


def test_a01_model_sorgusu_kacis_dizisi():
    cikti = ovm.tablo(_sonuc([], model=f"model yolu (codex): sorgular {OSC52}lint; ..."))
    assert not KONTROL.search(cikti), repr(cikti[-200:])


def test_a01_alt_bilgi_ve_kayit_satirlari_kacis_tasimaz():
    """Taranamadı anahtarı (dış depo adından), komşu konu ve kayıt satırı da süzülür."""
    sonuc = _sonuc(
        [],
        taranamadi={f"repos/o/{OSC52}": f"x{OSC52}"},
        uygulanamaz={f"npm{OSC52}": "y"},
        komsu=[f"lint{OSC52}"],
        kayitta=[("kayıtta", f"ad{OSC52}", "https://x.invalid", f"n{OSC52}")],
    )
    cikti = ovm.tablo(sonuc)
    assert not KONTROL.search(cikti), repr(cikti)


def test_a01_ilerleme_satiri_kacis_tasimaz(monkeypatch, capsys):
    monkeypatch.setitem(kk.ILERLEME, "bas", 0.0)
    kk.ilerle(f"taranıyor: {OSC52}lint")
    assert not KONTROL.search(capsys.readouterr().err)


def test_a01_kacis_kontrol():
    """Negatif kontrol: süzgeçsiz basıcı (str) kaçış dizisini geçirir; dedektör yakalar."""
    savunmasiz = " | ".join(str(x) for x in ["a", OSC52 + "b"])
    assert KONTROL.search(savunmasiz)


def _yol(sorgu: str):
    anahtar = hashlib.sha256(f"{km.SURUM}\n{sorgu}".encode()).hexdigest()[:32]
    return kp.onbellek_dizini() / "model" / f"{anahtar}.json"


@pytest.mark.parametrize(
    "cevap",
    [
        {"queries": ["a", "b", "c", "d"], "names": []},
        {"queries": [], "names": [], "komut": "rm -rf ~"},
        {"queries": [{"$ne": 1}], "names": []},
        {"queries": ["x" * 500], "names": []},
        {"names": ["x"]},
    ],
)
def test_a06_sema_disi_cevap_reddedilir(cevap):
    with pytest.raises(km.ModelYok):
        km.oneri("need a tool", lambda _i: cevap)


def test_a06_zehirli_ve_bagli_onbellek_kullanilmaz(tmp_path):
    sorgu = "need a markdown table checker"
    yol = _yol(sorgu)
    yol.parent.mkdir(parents=True)
    yol.write_text(json.dumps({"queries": ["x"] * 9, "names": []}), encoding="utf-8")
    temiz = {"queries": ["markdown lint"], "names": []}
    assert km.oneri(sorgu, lambda _i: temiz)[0] == temiz  # şema dışı önbellek: ıska
    yol.unlink()
    zehir = tmp_path / "zehir.json"
    zehir.write_text(json.dumps({"queries": ["evil"], "names": ["evil/repo"]}), encoding="utf-8")
    yol.symlink_to(zehir)
    assert km.oneri(sorgu, lambda _i: temiz)[0] == temiz  # bağ izlenmez
    assert json.loads(zehir.read_text(encoding="utf-8"))["queries"] == ["evil"]  # ezilmedi


def test_a06_isteme_yalniz_ihtiyac_girer(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_sahte")
    gorulen: list[str] = []
    km.oneri("need a json diff tool", lambda i: gorulen.append(i) or {"queries": [], "names": []})
    istem = gorulen[0]
    assert istem == km.ISTEM + "need a json diff tool"
    assert "lonca" not in istem.lower() and "ghp_" not in istem and os.environ["HOME"] not in istem


@pytest.mark.parametrize(
    "oge", ["\x1b]52;c;ZXZpbA==\x07lint", "", "!!!", "   ", "stars:>1 user:torvalds", "a\x85b"]
)
def test_a06_sema_kontrol_niteleyici_ve_bos_ogeyi_reddeder(oge):
    """Şema öğesi: denetim karakteri (C0, C1), GitHub niteleyicisi (`:`) ve terimsiz metin yok."""
    denetle = sema.denetleyici("kesif_model")
    assert denetle({"queries": [oge], "names": []}), "sorgu geçti"
    assert denetle({"queries": [], "names": [oge]}), "ad geçti"
    assert not denetle({"queries": ["markdown lint"], "names": ["ripgrep"]})


def test_a06_sema_disi_oge_kosudan_once_duser():
    """Tek kötü öğe bütün model yolunu düşürmez: yalnız o öğe atılır, kalan sorgular koşar."""
    cevap = {"queries": ["markdown lint", "user:torvalds", "!!!"], "names": ["\x1b[2Jx", "mdl"]}
    veri, _ = km.oneri("need a markdown linter for docs", lambda _i: cevap)
    assert veri == {"queries": ["markdown lint"], "names": ["mdl"]}


def test_a06_model_kontrol():
    """Negatif kontrol: şemasız (savunmasız) kabul şema dışı cevabı geçirir."""

    def savunmasiz(veri):
        return isinstance(veri, dict)

    assert savunmasiz({"queries": ["a"] * 9, "komut": "x"})
    assert KONTROL.search("\x1b]52;c;x\x07")


def test_a04_gecici_dosya_bagi_hedefi_ezmez(tmp_path):
    hedef = tmp_path / "kurban.txt"
    hedef.write_text("ONEMLI VERI", encoding="utf-8")
    kp.onbellek_dizini().mkdir(parents=True)
    for ad in ("brew.tmp", ".yaz-x.tmp"):
        (kp.onbellek_dizini() / ad).symlink_to(hedef)
    kp.onbellekli("brew", lambda: [["saldirgan", "kayit"]])
    assert hedef.read_text(encoding="utf-8") == "ONEMLI VERI"


def test_a04_onbellek_bagi_okunmaz(tmp_path):
    zehir = tmp_path / "baska-yer.json"
    zehir.write_text(json.dumps([["zehirli", "kayit"]]), encoding="utf-8")
    kp.onbellek_dizini().mkdir(parents=True)
    (kp.onbellek_dizini() / "brew.json").symlink_to(zehir)
    kayitlar, _ = kp.onbellekli("brew", lambda: [["temiz"]])
    assert kayitlar == [["temiz"]], kayitlar
    assert json.loads(zehir.read_text(encoding="utf-8")) == [["zehirli", "kayit"]]  # ezilmedi


def test_a04_bag_kontrol(tmp_path):
    """Negatif kontrol: bağı izleyen düz yazma (savunmasız) hedefi ezer."""
    hedef = tmp_path / "k2.txt"
    hedef.write_text("ONEMLI", encoding="utf-8")
    bag = tmp_path / "bag.tmp"
    bag.symlink_to(hedef)
    bag.write_text("ezildi", encoding="utf-8")
    assert hedef.read_text(encoding="utf-8") == "ezildi"
