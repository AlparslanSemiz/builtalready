"""Hakemin ikinci bakışı (`--derin`; ağsız, sahte hakem): tam README, bilinmeyen koşullar, hakemden
önceki sıra, parçalar, süre kutusu."""

import json
import re

from kesifci import hakem
from kesifci import model as km
from kesifci import once_var_mi as ovm
from kesifci._dis import claude_cli
from kesifci.kurallar import amac as kam
from kesifci.kurallar import hakem as kh
from kesifci.kurallar import hukum, kanit
from kesifci.test_hakem import CEVAP, hakemli, sonuc

__all__ = ["hakemli"]  # fikstür


def kosullar(istem):
    return json.loads(istem.split("Conditions: ", 1)[1].split("\n<<<DATA", 1)[0])


def _ikinci_sahte(sorulan, ikinci_dusur=False):
    def sor(istem):
        sorulan.append(istem)
        veri = json.loads(istem.split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
        if '"text": "Lint markdown."' in istem:  # ilk bakış: iş kanıtlı, girdi (lint) bilinmiyor
            ilk = [{"c": 1, "s": "met", "q": "a markdown linter"}]
            return {"items": [{"id": v["id"], "checks": ilk, "why": "ilk"} for v in veri]}
        if ikinci_dusur:
            raise km.ModelYok("claude 1")
        assert '"text": "lint markdown"' in istem  # yalnız bilinmeyen girdi koşulu
        return {"items": [{"id": v["id"], "checks": [{"c": 1, "s": "met",
                           "q": "it can lint markdown deeply"}], "why": "ikinci"}
                          for v in veri if v["name"] == "o/iyi"]}  # fmt: skip

    return sor


def test_ikinci_bakis_yalniz_derinde_tam_readme_ile_bilinmeyeni_sorar(modelli, monkeypatch):
    uzun = (
        "# iyi\nA markdown linter.\n\n" + "filler text. " * 200 + "\n\nIt can lint markdown deeply."
    )
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda yol, *a, **k: uzun if "o/iyi" in yol else (
        "# node\nA markdown linter."))  # fmt: skip
    sorulan = []
    s = sonuc()
    hakem.degerlendir(s, _ikinci_sahte(sorulan))  # hızlı kip: tek çağrı
    assert len(sorulan) == 1 and s["hakem"]["hukum"] == "dogrula"
    sorulan.clear()
    s = sonuc()
    hakem.degerlendir(s, _ikinci_sahte(sorulan), derin=True)
    assert "It can lint markdown deeply." in sorulan[-1]  # ilk bakış önbellekten
    assert s["hakem"]["hukum"] == "kullan" and s["adaylar"][0]["ad"] == "o/iyi"
    assert any(n.startswith("ikinci bakış: 2 aday, 1 koşul") for n in s["hakem"]["notlar"])
    assert s["adaylar"][0]["hakem"].startswith("uygun:")  # not ikinci bakışla güncellenir
    assert s["hakem"]["ayrinti"]["tam_readme"] is True
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda yol, *a, **k: uzun + " v2")  # önbellek ıskası
    s = sonuc()
    hakem.degerlendir(s, _ikinci_sahte([], ikinci_dusur=True), derin=True)
    assert s["hakem"]["hukum"] == "dogrula"
    assert any("ikinci bakış düştü" in n for n in s["hakem"]["notlar"])


def test_odakli_readme_bas_ve_kosul_paragraflari():
    from kesifci.kurallar import hakem as kh

    kisa = "kısa metin"
    assert kh.odakli_readme(kisa, {"matrix"}) == kisa
    uzun = "A" * 9000 + "\n\nilgisiz " * 2000 + "\n\nsends to Matrix rooms\n\n" + "B" * 30000
    sonuc_ = kh.odakli_readme(uzun, {"matrix"})
    assert len(sonuc_) <= kh.TAM_README and sonuc_.startswith("A" * 100)
    assert "sends to Matrix rooms" in sonuc_ and "B" * 100 not in sonuc_


def test_ikinci_bakis_yalniz_dogrula_adaylari_karma_sirada_bilineni_ezmez(modelli, monkeypatch):
    """İkinci bakış doğrulanacak ve "uygun" adayları sorar, adaylar ilk bakıştaki gibi ad
    karmasıyla ve sıra bilgisi olmadan gider; kanıtlı iş ezilmez, kanıtlı şartın tersi çelişkidir
    (kilitli L2: "kanunlar kapsam dışı" notu README'nin sonundaydı)."""
    from kesifci.kurallar import hakem as kh

    amac = kam.birlestir({"is": "Lint markdown.", "must": [
        {"metin": "lint markdown", "kaynak": "girdi"}, {"metin": "fix files", "kaynak": "girdi"}]},
        None)  # fmt: skip
    kosul = [kh.is_kosulu(amac, "x", is_varsayim=False), *kam.kosullar(amac)]
    adlar = ["o/z", "o/b", "o/uygun", "o/a"]  # sıra: o/z önde
    s = {"aranan": "x", "amac": amac, "adaylar": [{"ad": a} for a in adlar]}
    durum = {"o/z": {1: "met", 2: "met", 3: "unknown"}, "o/b": {1: "met", 2: "unknown", 3: "met"},
             "o/uygun": {1: "met", 2: "met", 3: "met"},
             "o/a": {1: "met", 2: "unknown", 3: "met"}}  # fmt: skip
    yargi = ({a: kh.etiket(kosul, d) for a, d in durum.items()}, durum)
    readme = "It does not lint markdown or fix files at all, sadly."
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda *a, **k: readme)
    sorulan = []

    def sor(istem):
        sorulan.append(istem)
        veri = json.loads(istem.split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
        bozan = [{"c": c, "s": "violated", "q": "does not lint markdown or fix files"}
                 for c in (1, 2)]  # fmt: skip
        return {"items": [{"id": v["id"], "checks": bozan, "why": "w"} for v in veri]}

    (etiketler, durumlar), _ = hakem.ikinci_bakis(s, kosul, yargi, sor)
    veri = json.loads(sorulan[0].split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
    beklenen = kh.havuz([{"ad": a} for a in ("o/z", "o/b", "o/uygun", "o/a")])
    assert [(v["id"], v["name"]) for v in veri] == [(i, a["ad"]) for i, a in beklenen]
    assert durumlar["o/b"][2] == "violated" and etiketler["o/b"][0] == "elendi"  # açık olan
    assert durumlar["o/z"][1] == "met"  # kanıtlı iş ezilmez
    assert durumlar["o/uygun"][2] == kanit.CELISKI  # kanıtlı şart: "kullan" olmaz, elenmez de
    assert etiketler["o/uygun"][0] == "is_kanitli"
    ay = hukum.ayrinti("o/uygun", kosul, durumlar["o/uygun"])
    assert ay["dogrula"] == ["lint markdown (README'nin devamı tersini söylüyor)"]


def test_ikinci_bakisin_sure_kutusu_120(hakemli, monkeypatch):
    sureler, asil = [], hakem.sorucu

    def sorucu(aile, model, sure=None):
        sureler.append(sure)
        return _ikinci_sahte([])

    monkeypatch.setattr(hakem, "sorucu", sorucu)
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda *a, **k: "# x\nA markdown linter.")
    hakem.degerlendir(sonuc(), derin=True)
    assert sureler == [None, hakem.IKINCI_SURE] and hakem.IKINCI_SURE == 120
    kosulan = []
    cikti = json.dumps({"type": "result", "structured_output": CEVAP, "num_turns": 1})
    monkeypatch.setattr(
        claude_cli, "kos", lambda _k, ortam: kosulan.append(ortam) or (0, cikti, "")
    )
    asil("claude", "sonnet", hakem.IKINCI_SURE)("istem")
    assert kosulan[-1].zaman_asimi == 120


def test_ikinci_bakis_uygun_adayin_bilinmeyen_istenmeyenini_de_sorar(modelli, monkeypatch):
    """İlk bakış README'nin başını görür; istenmeyen sonda geçiyorsa aday "uygun" kalıp öne
    geçerdi. İkinci bakış tam README'de ihlali bulunca aday elenir."""
    son = "# x\nA markdown linter.\n\n" + "dolgu metni. " * 300 + "\n\nIt uses Node.js runtime."
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda yol, *a, **k: son)

    def sor(istem):
        veri = json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", istem)[1])
        if "It uses Node.js runtime." not in istem:  # ilk bakış: README'nin başı
            d = [{"c": c, "s": "met", "q": "a markdown linter"} for c in (1, 2)]
            return {"items": [{"id": v["id"], "checks": d, "why": "ilk"} for v in veri]}
        no = next(k["id"] for k in kosullar(istem) if k["text"] == "Node.js")
        d = [{"c": int(no[1:]), "s": "violated", "q": "it uses node.js runtime"}]
        return {"items": [{"id": v["id"], "checks": d, "why": "node"}
                          for v in veri if v["name"] == "o/node"]}  # fmt: skip

    s = sonuc()
    hakem.degerlendir(s, sor, derin=True)
    etiketler = s["hakem"]["etiketler"]
    assert etiketler == {"o/node": "elendi", "o/iyi": "uygun"} and s["adaylar"][0]["ad"] == "o/iyi"


def test_ikinci_bakis_kisa_readmeli_tanidik_araci_geri_getirir_parcali(modelli, monkeypatch):
    """Gerçek koşu (kilitli L1, 16.12): README'si kısa başlayan tanınmış araç "kısmen" kalıp az
    bilinenlerin ardına düşüyordu. Hakemden önceki sırayla ilk adaylar tam README'yle sorulur; on
    aday iki parçadır, düşen parça ötekini düşürmez."""
    son = "# x\nWelcome.\n\n" + "dolgu metni. " * 300 + "\n\nIt is a markdown linter for everyone."
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda yol, *a, **k: son)
    s = sonuc()
    s["adaylar"] = [{"ad": f"o/d{i}", "link": "", "aciklama": "x", "kaynak": ["hn"], "yildiz": 1}
                    for i in range(12)]  # fmt: skip
    ikinciler = []

    def sor(istem):
        veri = json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", istem)[1])
        if len(veri[0]["readme"]) <= kh.README_AZAMI:  # ilk bakış: giriş hiçbir şey söylemiyor
            return {"items": [{"id": v["id"], "checks": [], "why": "ilk"} for v in veri]}
        ikinciler.append({v["name"] for v in veri})
        if "o/d0" not in ikinciler[-1]:
            raise km.ModelYok("claude 1")
        d = [{"c": c, "s": "met", "q": "it is a markdown linter"} for c in (1, 2)]
        return {"items": [{"id": v["id"], "checks": d, "why": "son"} for v in veri]}

    hakem.degerlendir(s, sor, derin=True)
    assert sorted(map(len, ikinciler)) == [hakem.IKINCI_PARCA] * 2
    assert set().union(*ikinciler) == {f"o/d{i}" for i in range(hakem.IKINCI_ADAY)}
    etiketler = s["hakem"]["etiketler"]
    uygun = {ad for ad, e in etiketler.items() if e == "uygun"}
    assert uygun == next(p for p in ikinciler if "o/d0" in p)
    assert any("cevapsız 5" in n for n in s["hakem"]["notlar"])
