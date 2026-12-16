"""Hakem bağdaştırıcısı (T4; sahte model, ağsız): havuzun README'si okunur, cevap önbellekten
ikinci kez sorulmaz, hakem düşerse sıra aynı ve hüküm yok (sonuç eksik sayılmaz); Claude yolu
araçsız, ayarsız, oturumsuz, süre kutulu ve modeli ortamdan; tabloda hüküm satırı ve sütun."""

import json
import re
import threading
from typing import Any

import pytest

from omurga.kesif import amac, butce, hakem, kucuk
from omurga.kesif import kaynak_yuva as ky
from omurga.kesif import model as km
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import ag, claude_cli, sema
from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import tablo as kt

AMAC = kam.birlestir(
    {"is": "Lint markdown.", "must": [{"metin": "lint markdown", "kaynak": "girdi"}],
     "must_not": [{"metin": "Node.js", "kaynak": "girdi"}]}, None,
)  # fmt: skip
CEVAP = {"items": []}


def sonuc() -> dict[str, Any]:
    adaylar = [{"ad": ad, "link": f"https://github.com/{ad}", "aciklama": "markdown linter",
                "yildiz": 5, "kaynak": ["hn"]} for ad in ("o/node", "o/iyi")]  # fmt: skip
    return {"aranan": "markdown linter please", "adaylar": adaylar, "amac": AMAC,
            "bakilan_kaynaklar": ["github-arama", "model"], "taranamadi": {}, "uygulanamaz": {},
            "kayitta": [], "ad_tahmini": {"verilen": ["o/iyi"], "bulunan": ["o/iyi"]}}  # fmt: skip


@pytest.fixture
def hakemli(modelli, monkeypatch):
    monkeypatch.setenv(amac.ANAHTAR, "1")
    okunan = []

    def gh(yol, parametre=None, ham=False):
        okunan.append(yol)
        return "# node\nUses Node.js runtime." if "o/node" in yol else "# iyi\nA markdown linter."

    monkeypatch.setattr(ovm.kk, "github", gh)
    return okunan


def sor_sahte(sorulan):
    def sor(istem):
        sorulan.append(istem)
        veri = json.loads(istem.split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
        kimlik = {v["name"]: v["id"] for v in veri}
        return {"items": [
            {"id": kimlik["o/node"], "checks": [{"c": 3, "s": "violated", "q": "uses node.js"}],
             "why": "node"},
            {"id": kimlik["o/iyi"], "checks": [{"c": 1, "s": "met", "q": "a markdown linter"},
                                               {"c": 2, "s": "met", "q": "a markdown linter"},
                                               {"c": 3, "s": "met", "q": "uydurma alıntı"}],
             "why": "iyi"}]}  # fmt: skip

    return sor


def test_readme_okunur_elenen_sona_onbellek_ikinci_kez_sormaz(hakemli):
    sorulan = []
    s = sonuc()
    hakem.degerlendir(s, sor_sahte(sorulan))
    assert sorted(hakemli) == ["repos/o/iyi/readme", "repos/o/node/readme"]
    assert [a["ad"] for a in s["adaylar"]] == ["o/iyi", "o/node"]
    assert s["hakem"]["hukum"] == "kullan" and s["hakem"]["bagdastirici"] == "claude/sonnet"
    assert "Uses Node.js runtime." in sorulan[0]  # README hakeme gider, yıldız gitmez
    hakem.degerlendir(sonuc(), sor_sahte(sorulan))
    assert len(sorulan) == 1  # aynı istem önbellekten


def test_hakem_duserse_sira_ayni_hukum_yok_sonuc_eksik_degil(hakemli):
    s = sonuc()
    hakem.degerlendir(s, lambda _: (_ for _ in ()).throw(km.ModelYok("codex 3")))
    assert [a["ad"] for a in s["adaylar"]] == ["o/node", "o/iyi"]
    assert s["hakem"] == {"hukum": None, "neden": "hakem kullanılamadı: claude: codex 3"}
    assert s["modeller"] == {"hakem": "-", "dusen": {"hakem": "claude: codex 3"}}
    assert kt.eksik_nedenleri(s) == []
    tablo = ovm.tablo(s)
    assert "Hüküm: yok (hakem kullanılamadı" in tablo and "| hakem |" in tablo
    bos = sonuc() | {"amac": None}
    hakem.degerlendir(bos, lambda _: pytest.fail("amaçsız hakem çağrıldı"))
    assert bos["hakem"] == {"hukum": None, "neden": "amaç belirtimi yok"}


def test_claude_yolu_aracsiz_ayarsiz_sure_kutulu_model_ortamdan(monkeypatch):
    kosulan = []

    def kos(komut, ortam):
        kosulan.append((komut, ortam))
        sonuc_ = {"type": "result", "structured_output": CEVAP, "num_turns": 1}
        return 0, json.dumps(sonuc_), ""

    monkeypatch.setattr(claude_cli, "kos", kos)
    monkeypatch.setenv(hakem.BAGDASTIRICI, "claude")
    monkeypatch.delenv(hakem.MODEL, raising=False)
    aileler, model = hakem.bagdastirici()
    assert hakem.sorucu(aileler[0], model)("istem") == CEVAP and model == "sonnet"
    assert aileler == ("claude",)  # açık seçim yalnız o
    komut, ortam = kosulan[0]
    assert komut[komut.index("--tools") + 1] == "" and komut[komut.index("--model") + 1] == "sonnet"
    assert komut[komut.index("--setting-sources") + 1] == "" and "--no-session-persistence" in komut
    assert ortam.girdi == "istem" and ortam.zaman_asimi == hakem.SURE == 90
    assert set(ortam.degiskenler) <= {"PATH", "HOME", "LANG", "USER"}
    monkeypatch.setenv(hakem.MODEL, "opus")
    assert hakem.bagdastirici() == (("claude",), "opus")
    monkeypatch.setattr(claude_cli, "kos", lambda *_: (1, "", "kimlik TOKEN=gizli"))
    with pytest.raises(km.ModelYok) as hata:
        hakem.sorucu("claude", "sonnet")("istem")
    assert "gizli" not in str(hata.value)
    monkeypatch.setenv(hakem.BAGDASTIRICI, "baska")
    assert hakem.bagdastirici()[0] == ("claude", "codex")  # tanınmayan değer: arayanın tersi


def test_tara_hakemi_yalniz_anahtarla_ve_model_acikken_cagirir(bos_ag, monkeypatch):
    cagri = []
    monkeypatch.setattr(
        ovm.hakem, "degerlendir", lambda s, derin: cagri.append((s["aranan"], derin))
    )
    monkeypatch.delenv(amac.ANAHTAR, raising=False)
    ovm.tara("disk usage")
    assert cagri == []
    monkeypatch.setenv(amac.ANAHTAR, "1")
    ovm.tara("disk usage", model=False)
    assert cagri == []
    ovm.tara("disk usage")
    assert cagri == [("disk usage", False)]
    ovm.tara("disk usage", model=ovm.km.Hazir(derin=True))
    assert cagri[-1] == ("disk usage", True)  # `--derin`: ikinci bakış


def test_hakem_arayanin_tersi_havuzda_web_adaylari_ters_duserse_kalan_aile_notla(
    hakemli, monkeypatch
):
    assert hakem.bagdastirici({"codex"})[0] == ("claude", "codex")
    assert hakem.bagdastirici({"claude"})[0] == ("codex", "claude")
    assert hakem.bagdastirici({"claude", "codex"})[0] == ("claude", "codex")  # ikisi de aradı
    assert hakem.bagdastirici() == (("claude", "codex"), "sonnet")  # öneri ailesi bilinmez: Codex
    assert hakem.arayanlar({"web": {"aile": "claude+codex"}}) == {"claude", "codex"}
    assert hakem.arayanlar({"modeller": {"oneri": "claude"}}) == {"claude"}  # web yok: öneri
    monkeypatch.setenv(hakem.BAGDASTIRICI, "codex")
    assert hakem.bagdastirici({"codex"}) == (("codex",), "sonnet")
    monkeypatch.delenv(hakem.BAGDASTIRICI)
    s = sonuc()
    uzak = [{"ad": f"o/d{i}", "link": "", "aciklama": "x", "kaynak": ["hn"]} for i in range(30)]
    s["adaylar"] += [*uzak, {"ad": "o/web", "link": "", "aciklama": "x", "kaynak": ["web"]}]
    s["web"] = {"aile": "codex", "adaylar": [{"ad": "o/web"}]}
    sorulan = []
    hakem.degerlendir(s, lambda istem: sorulan.append(istem) or CEVAP)
    assert '"name": "o/web"' in "".join(sorulan)  # kaynaşmış listede 33. sırada, havuzda
    s = sonuc() | {"dizin_komsu": ["o/d29"]}
    s["adaylar"] += uzak
    sorulan.clear()
    hakem.degerlendir(s, lambda istem: sorulan.append(istem) or CEVAP)
    assert '"name": "o/d29"' in "".join(sorulan) and '"name": "o/d28"' not in "".join(
        sorulan
    )  # dizin komşusu
    monkeypatch.setattr(claude_cli, "kos", lambda *_: (1, "", "kota"))
    monkeypatch.setattr(km.mc, "codex_sor", lambda istem, sema_adi, sure: CEVAP)
    s = sonuc() | {"web": {"aile": "codex", "adaylar": []}}
    hakem.degerlendir(s)  # Claude düşer: aynı istem bir kez Codex'e (arayanla aynı aile)
    assert s["hakem"]["bagdastirici"] == "codex/-"
    assert "arayan ve yargılayan aynı aile (codex)" in s["hakem"]["notlar"]
    assert s["modeller"] == {"hakem": "codex", "dusen": {"hakem": "claude: claude 1"}}


def test_katalog_disi_ad_tahmini_reposla_dogrulanir_404_bosluk_degil(modelli, monkeypatch):
    def gh_oku(yol, parametre=None, ham=False):
        if yol.endswith("/readme"):
            return "# x\nA markdown linter."
        if yol == "repos/o/var":
            return json.dumps({"full_name": "o/var", "html_url": "https://github.com/o/var",
                               "stargazers_count": 3})  # fmt: skip
        if yol == "repos/o/kota":
            raise ovm.Taranamadi("HTTP", None, ag.Http(503))
        raise ovm.Taranamadi("gh: Not Found", None, ag.Http(404))

    monkeypatch.setattr(ovm.kk, "gh_oku", gh_oku)
    s = sonuc()
    s["ad_tahmini"] = {
        "verilen": ["o/iyi", "o/var", "o/uydurma", "yalniz-ad"],
        "bulunan": ["o/iyi"],
    }
    s["adaylar"] += [{"ad": f"o/d{i}", "link": "", "aciklama": "x", "kaynak": ["hn"]}
                     for i in range(30)]  # fmt: skip
    sorulan = []
    with butce.kayit() as arama:
        arama["atlanan"].append("q · bütçe")
        hakem.degerlendir(s, lambda istem: sorulan.append(istem) or CEVAP)
    assert s["hakem"]["butce_disi"] == 1
    assert '"name": "o/var"' in "".join(sorulan) and "o/uydurma" not in "".join(sorulan)
    assert next(a for a in s["adaylar"] if a["ad"] == "o/var")["kaynak"] == ["model"]
    assert not any("okunamadı" in n for n in s["hakem"]["eksik"])  # 404 boşluk değil
    s = sonuc() | {"ad_tahmini": {"verilen": ["o/kota"], "bulunan": []}}
    adlar, okunamadi, denenen = hakem.ad_tahminleri(s)
    assert (adlar, okunamadi, denenen) == ([], 1, 1)
    s = sonuc() | {"ad_tahmini": {"verilen": ["o/uydurma"], "bulunan": []}}
    assert hakem.ad_tahminleri(s) == ([], 0, 1)  # 404 uydurmadır, okunamadı değil
    s = sonuc() | {"ad_tahmini": {"verilen": ["o/var", "o/uydurma"], "bulunan": []}}
    assert hakem.ad_tahminleri(s) == (["o/var"], 0, 1)  # doğrulanan havuzdadır: paydada bir kez


def test_ayni_aile_secilirse_hukumde_not(hakemli, monkeypatch):
    monkeypatch.setenv(hakem.BAGDASTIRICI, "codex")
    s = sonuc()
    hakem.degerlendir(s, sor_sahte([]))
    assert s["hakem"]["notlar"] == ["arayan ve yargılayan aynı aile (codex)"]
    assert "arayan ve yargılayan aynı aile (codex)" in kt.tablo(s, [])


def test_okunamayan_readme_sayilir_404_sayilmaz(monkeypatch):
    def gh_oku(yol, parametre=None, ham=False):
        durum = {"repos/o/yok/readme": 404, "repos/o/kota/readme": 503}.get(yol)
        if durum:
            raise ovm.Taranamadi("HTTP", None, ag.Http(durum))
        return "# ok\nfine"

    monkeypatch.setattr(ovm.kk, "gh_oku", gh_oku)
    adaylar = [{"ad": a} for a in ("o/yok", "o/kota", "o/ok", "yalniz-ad")]
    assert hakem.readme_oku(adaylar) == 1 and adaylar[2]["readme_hakem"] == "ok fine"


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
    from omurga.kesif.kurallar import hakem as kh

    kisa = "kısa metin"
    assert kh.odakli_readme(kisa, {"matrix"}) == kisa
    uzun = "A" * 9000 + "\n\nilgisiz " * 2000 + "\n\nsends to Matrix rooms\n\n" + "B" * 30000
    sonuc_ = kh.odakli_readme(uzun, {"matrix"})
    assert len(sonuc_) <= kh.TAM_README and sonuc_.startswith("A" * 100)
    assert "sends to Matrix rooms" in sonuc_ and "B" * 100 not in sonuc_


def test_ikinci_bakis_yalniz_dogrula_adaylari_karma_sirada_bilineni_ezmez(modelli, monkeypatch):
    """İkinci bakış yalnız işi kanıtlı (doğrula) adayları sorar, adaylar ilk bakıştaki gibi ad
    karmasıyla ve sıra bilgisi olmadan gider; kanıtlı durum ikinci bakışta ezilmez."""
    from omurga.kesif.kurallar import hakem as kh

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
    beklenen = kh.havuz([{"ad": a} for a in ("o/z", "o/b", "o/a")])
    assert [(v["id"], v["name"]) for v in veri] == [(i, a["ad"]) for i, a in beklenen]
    assert durumlar["o/z"][2] == "met" and durumlar["o/b"][3] == "met"  # kanıtlı ezilmez
    assert durumlar["o/z"][3] == "violated" and etiketler["o/z"][0] == "elendi"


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


def test_havuz_parcalari_ayni_anda_her_aday_bir_kez_dusen_parca_yargilanmamis(hakemli, monkeypatch):
    """Havuz `PARCA`'lık isteklere bölünüp aynı anda sorulur (büyük havuz süre kutusunu aşmasın);
    kimlikler parçalar arasında tektir, cevaplar birleşir. Bir parça düşerse ötekilerin hükmü
    kalır, düşenin adayları yargılanmamış sayılır; hepsi düşerse hüküm yok."""
    monkeypatch.setattr(hakem, "readme_oku", lambda _: 0)
    ayni_anda = threading.Barrier(3, timeout=5)
    sorulan: list[list[dict]] = []

    def veriler(istem):
        return json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", istem)[1])

    def sor(istem):
        sorulan.append(p := veriler(istem))
        ayni_anda.wait()  # sırayla sorulsaydı burada takılırdı
        return {"items": [{"id": v["id"], "checks": [], "why": "x"} for v in p]}

    s = sonuc()
    s["adaylar"] = [{"ad": f"o/d{i}", "link": "", "aciklama": "x", "kaynak": ["hn"]}
                    for i in range(25)]  # fmt: skip
    hakem.degerlendir(s, sor)
    kimlikler = [v["id"] for p in sorulan for v in p]
    assert sorted(map(len, sorulan)) == [1, hakem.PARCA, hakem.PARCA]
    assert sorted(kimlikler) == list(range(1, 26)) and s["hakem"]["kapsam"]["yargilanan"] == 25

    def biri_duser(istem):
        if len(p := veriler(istem)) == 1:
            raise km.ModelYok("süre doldu")
        return {"items": [{"id": v["id"], "checks": [], "why": "x"} for v in p]}

    s["adaylar"] = [a | {"hakem": None, "aciklama": "y"} for a in s["adaylar"]]
    hakem.degerlendir(s, biri_duser)
    assert s["hakem"]["kapsam"]["yargilanan"] == 24
    assert s["modeller"]["dusen"]["hakem"] == "claude: süre doldu"


def test_havuzun_en_buyugunde_her_kimlik_semaya_uyar():
    """Havuz tavanı (ana liste, ad tahminleri, web, komşu, ek kanallar) şemadaki kimlik sınırını
    aşmaz: aşsaydı o parçanın bütün cevabı şemadan dönerdi."""
    azami = kh.HAVUZ + 8 + hakem.WEB_HAVUZ + ky.KOMSU_ONDE * ky.KOMSU_BASI + kucuk.HAVUZ_AZAMI
    denetle = sema.denetleyici("kesif_hakem")
    assert not denetle({"items": [{"id": azami, "checks": [], "why": "x"}]})


def test_ikinci_bakis_uygun_adayin_bilinmeyen_istenmeyenini_de_sorar(modelli, monkeypatch):
    """İlk bakış README'nin başını görür; istenmeyen sonda geçiyorsa aday "uygun" kalıp öne
    geçerdi. İkinci bakış tam README'de ihlali bulunca aday elenir."""
    son = "# x\nA markdown linter.\n\n" + "dolgu metni. " * 300 + "\n\nIt uses Node.js runtime."
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda yol, *a, **k: son)

    def sor(istem):
        veri = json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", istem)[1])
        if '"text": "Lint markdown."' in istem:
            d = [{"c": c, "s": "met", "q": "a markdown linter"} for c in (1, 2)]
            return {"items": [{"id": v["id"], "checks": d, "why": "ilk"} for v in veri]}
        assert '"text": "Node.js"' in istem and '"text": "lint markdown"' not in istem
        d = [{"c": 1, "s": "violated", "q": "it uses node.js runtime"}]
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


def test_eski_adla_tahmin_listedeki_depoyu_ikinci_kez_eklemez(modelli, monkeypatch):
    depo = {"full_name": "o/iyi", "html_url": "https://github.com/o/iyi", "stargazers_count": 5}
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda *a, **k: json.dumps(depo))
    s = sonuc() | {"ad_tahmini": {"verilen": ["eski/iyi"], "bulunan": []}}
    assert hakem.ad_tahminleri(s) == (["o/iyi"], 0, 0)
    assert [a["ad"] for a in s["adaylar"]] == ["o/node", "o/iyi"]


def test_readme_okunurken_sondaki_sinirlama_isteme_girer(modelli, monkeypatch):
    uzun = (
        "# x\n" + "A markdown linter for everyone. " * 60 + "\n\nHTML is not supported here at all."
    )
    monkeypatch.setattr(ovm.kk, "gh_oku", lambda *a, **k: uzun)
    adaylar = [{"ad": "o/x", "aciklama": "x"}]
    assert hakem.readme_oku(adaylar) == 0
    assert kh.aday_verisi(adaylar[0])["readme"].endswith("HTML is not supported here at all.")
