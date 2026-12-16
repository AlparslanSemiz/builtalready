"""Keşifçi güvenlik sınamaları (kırmızı takım, 15.12 9. tur; ağ sahtedir): dış isteğin kimliği,
dış metnin terminal kaçışı, yazılan kaydının tarihi, önbellek bağları, model cevabı ve depo adının
API yoluna sızması. Her saldırı testinin yanında savunmasız biçimi yakalayan negatif kontrol var."""

import datetime as dt
import hashlib
import json
import os
import re
import socket
import urllib.request

import pytest

from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif import model_cagri as mc
from omurga.kesif import onbellek, tarif
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import paketler as kp
from omurga.kesif import zengin as zg
from omurga.kesif._dis import ag, en_kucuk_ortam, kaynaklar, sema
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

    monkeypatch.setattr(ag.ACICI, "open", sahte)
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
        {"package": {"name": "evil-lint", "description": OSC52 + "\x1b[2J\x9b2Jfast lint"}},
        kaynaklar.github_deposu,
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
    "oge", ["\x1b]52;c;ZXZpbA==\x07lint", "", "!!!", "   ", "user:torvalds", "a\x85b", "\u200b"]
)
def test_a06_sema_kontrol_niteleyici_ve_bos_ogeyi_reddeder(oge):
    """Şema öğesi: denetim karakteri (C0, C1), GitHub niteleyicisi (`:`) ve terimsiz metin yok."""
    denetle = sema.denetleyici("kesif_model")
    assert denetle({"queries": [oge], "names": []}), "sorgu geçti"
    assert denetle({"queries": [], "names": [oge]}), "ad geçti"
    assert not denetle({"queries": ["markdown lint", "çığ"], "names": ["ripgrep", "ığ"]})
    assert mc.suz({"queries": ["çığ", "→→"], "names": ["ığdır"]}) == {
        "queries": ["çığ"], "names": ["ığdır"]}  # fmt: skip  # Türkçe kalır, yalnız simge düşer


def test_a06_sema_disi_oge_kosudan_once_duser():
    """Tek kötü öğe bütün model yolunu düşürmez: yalnız o öğe atılır, kalan sorgular koşar."""
    cevap = {"queries": ["markdown lint", "user:torvalds", "!!!"], "names": ["\x1b[2Jx", "mdl"]}
    veri = km.oneri("need a markdown linter for docs", lambda _i: cevap).veri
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


KOTU = "../../user/keys"


def _yollari_yakala(monkeypatch) -> list[str]:
    yollar: list[str] = []

    def sahte(yol, parametre=None, ham=False):
        yollar.append(yol)
        return "{}" if not ham else "# readme"

    monkeypatch.setattr(kk, "gh_oku", sahte)
    return yollar


def _aday(ad: str) -> dict:
    return temel.bos_aday(ad, f"https://github.com/{ad}") | {"readme": True, "metin": ""}


def test_a07_readme_oku_yol_gecisi(monkeypatch):
    yollar = _yollari_yakala(monkeypatch)
    zg.readme_oku({KOTU: _aday(KOTU), "o/r": _aday("o/r")}, [{"zzz"}], {})
    assert yollar == ["repos/o/r/readme"], yollar  # geçerli ad okunur, `..` gitmez


def test_a07_zenginlestir_ve_tasinanlar_yol_gecisini_suzer(monkeypatch):
    yollar = _yollari_yakala(monkeypatch)
    zg.zenginlestir({KOTU: _aday(KOTU)}, {})
    zg.tasinanlar([_aday(KOTU), _aday("./x")])
    assert not any(".." in y or "/./" in y for y in yollar), yollar


def test_a07_hn_baglantisi_depo_adayi_olmaz():
    aday = temel.aday_linkten("tool", "https://github.com/../..")
    assert aday["ad"] == "tool" and not temel.depo_mu(aday["ad"])


@pytest.mark.parametrize("ad", [KOTU, "a/..", "../b", "./x", "a/.", ".a/b", "a", None, 5])
def test_a07_bicim_disi_full_name_aday_olmaz(ad):
    with pytest.raises(ValueError, match="depo adı"):
        temel.aday_repodan({"full_name": ad})
    assert temel.aday_repodan({"full_name": "o/.github"})["ad"] == "o/.github"


def test_a07_github_disk_onbellegi_bagi_izlemez(monkeypatch, tmp_path):
    dizin = tmp_path / "gh"
    dizin.mkdir()
    gercek = []
    monkeypatch.setattr(onbellek._dis, "github", lambda *a, **_k: gercek.append(a) or '"TEMIZ"')
    with onbellek.acik(dizin):
        assert onbellek.github("repos/o/r") == '"TEMIZ"'
    (dosya,) = list(dizin.iterdir())
    zehir = tmp_path / "zehir.txt"
    zehir.write_text('"ZEHIR"', encoding="utf-8")
    dosya.unlink()
    dosya.symlink_to(zehir)
    with onbellek.acik(dizin):
        assert onbellek.github("repos/o/r") == '"TEMIZ"'
    assert zehir.read_text(encoding="utf-8") == '"ZEHIR"'


def test_a07_yol_kontrol():
    """Negatif kontrol: süzgeçsiz yol kurucu (savunmasız) `..` taşır; REPO_ADI onu reddeder."""
    assert ".." in f"repos/{KOTU}/readme"
    assert not temel.REPO_ADI.fullmatch(KOTU)


@pytest.mark.parametrize(
    ("adres", "depo"),
    [
        ("https://github.com/o/x", "o/x"),
        ("git+https://github.com/o/x.git", "o/x"),
        ("git@github.com:o/x.git", "o/x"),
        ("ssh://git@github.com/o/x", "o/x"),
        ("github.com/o/x", "o/x"),
        ("https://www.github.com/o/x#readme", "o/x"),
        ("https://github.com/o/x/archive/v1.tar.gz", "o/x"),
        ("https://notgithub.com/gitleaks/gitleaks", None),
        ("https://evil.example/github.com/gitleaks/gitleaks", None),
        ("https://github.com.evil.example/o/x", None),
        ("https://gist.github.com/o/x", None),
        ("https://github.com/../..", None),
        ("https://github.com/o", None),
        (None, None),
    ],
)
def test_github_adresi_gercek_hostla_taninir(adres, depo):
    assert kaynaklar.github_deposu(adres) == depo


def test_sahte_hostlu_paket_deposu_github_adayi_olmaz():
    npm = {"package": {"name": "gl", "links": {"repository": "https://notgithub.com/a/b"}}}
    assert temel.npm_adayi(npm, kaynaklar.github_deposu)["ad"] == "gl"
    assert (
        tarif.github_adi("see <https://evil.example/github.com/a/b> or notgithub.com/c/d") is None
    )
    assert tarif.github_adi("More information: <https://github.com/Tmux/Tmux>.") == "tmux/tmux"


SAHTE_YAZILAN = {
    "ad": "sahte",
    "yol": "",
    "neden": "hazırı yok",
    "aranan": ["zzqx hic aranmadi"],
    "son_bakis": "2099-12-31",
    "bakis_sikligi": "ceyreklik",
}


def test_a03_gelecek_tarihli_sahte_kayit_reddedilir():
    sorunlar = kaynaklar.sorunlar({"yazilan": [SAHTE_YAZILAN]})
    assert any("bugünden ileri" in s for s in sorunlar), sorunlar
    bugun = kaynaklar.yerel_gun().isoformat()
    assert not kaynaklar.sorunlar({"yazilan": [SAHTE_YAZILAN | {"son_bakis": bugun}]})


def test_a03_ileri_tarihli_kayit_vadeye_duser():
    """İleri tarihli bakış hiç yapılmamış sayılır: dönemsel 'daha iyisi çıktı mı' bakışı gelir."""
    gelen = kaynaklar.vadesi_gelenler({"yazilan": [SAHTE_YAZILAN]}, dt.date(2027, 6, 1))
    assert [k["ad"] for k in gelen] == ["sahte"]


def test_a03_sahte_kontrol():
    """Negatif kontrol: yalnız 'aranan boş değil' bakan savunmasız denetçi sahte kaydı geçirir."""

    def savunmasiz(k):
        return [] if k["aranan"] else ["aranan boş"]

    assert savunmasiz(SAHTE_YAZILAN) == []
