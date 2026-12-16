"""Keşifçi'nin model yolu (gerçek CLI çağrılmaz; sahte `sor`): öneri önbellekten ikinci kez modeli
çağırmaz, şema dışı cevap reddedilir, model yoksa liste aynen kalır ve neden yazılır; sorgular
tarama hattından, adlar yalnız katalogdan geçer (uydurma ad aday olmaz); kısa sorgu model görmez."""

import collections
import json
import os
import socket
import time

import pytest

from omurga.kesif import _dis
from omurga.kesif import katalog as kc
from omurga.kesif import model as km
from omurga.kesif import model_cagri as mc
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import claude_cli, codex_cli, sema

CUMLE = "I need a web server that sits in front of my apps and gets TLS certificates on its own"
ONERI = {"queries": ["reverse proxy automatic https"], "names": ["caddy", "uydurma-arac", "../x"]}


def sayan(cevap):
    sorulan = []

    def sor(istem):
        sorulan.append(istem)
        if isinstance(cevap, Exception):
            raise cevap
        return cevap

    return sor, sorulan


def test_oneri_onbellekte_ikinci_kez_sormaz_kapaliysa_sormaz(modelli, monkeypatch):
    sor, sorulan = sayan(ONERI)
    assert km.oneri(CUMLE, sor)[:2] == (ONERI, "") and km.oneri(CUMLE, sor)[:2] == (ONERI, "")
    assert len(sorulan) == 1 and sorulan[0] == km.ISTEM + CUMLE  # istemde yalnız ihtiyaç
    km.oneri(CUMLE + " too", sor)
    assert len(sorulan) == 2  # başka metin: başka önbellek anahtarı
    monkeypatch.setattr(km, "SURUM", "2")  # istem sürümü önbellek anahtarında
    km.oneri(CUMLE, sor)
    assert len(sorulan) == 3
    monkeypatch.setenv("LONCA_MODELSIZ", "1")
    with pytest.raises(km.ModelYok, match="kapalı"):
        km.oneri("yeni cümle", sor)


@pytest.mark.parametrize(
    "cevap",
    [
        {"queries": [1], "names": []},
        {"queries": ["a", "b", "c", "d"], "names": []},
        {"queries": [], "names": ["x" * 101]},
        {"queries": [], "names": [], "komut": "rm -rf /"},
        {"queries": "a b"},
    ],
)
def test_sema_disi_cevap_reddedilir_onbellege_girmez(modelli, cevap):
    sor, sorulan = sayan(cevap)
    for _ in range(2):
        with pytest.raises(km.ModelYok, match="şemaya uymuyor"):
            km.oneri(CUMLE, sor)
    assert len(sorulan) == 2


def sonuc(adaylar):
    return {"aranan": CUMLE, "adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": {},
            "uygulanamaz": {}}  # fmt: skip


def genislet(s, tara, sor):
    """Özgün taraması hazır `s` olan model yolu (alt sorgular `tara`dan)."""
    return km.genislet(s["aranan"], lambda q: s if q == s["aranan"] else tara(q), sor)


def aday(ad, kaynak="hn"):
    return {"ad": ad, "link": f"https://github.com/{ad}", "yildiz": 1, "kaynak": [kaynak]}


def test_model_yoksa_liste_aynen_neden_yazilir(modelli):
    s = sonuc([aday("x/y")])
    sor, _ = sayan(km.ModelYok("codex koşmadı: [Errno 2] No such file or directory: 'codex'"))
    genislet(s, lambda q: pytest.fail("model yokken ek tarama"), sor)
    assert [a["ad"] for a in s["adaylar"]] == ["x/y"] and "model" not in s["bakilan_kaynaklar"]
    assert s["model"].startswith("model yolu kullanılamadı: codex: codex koşmadı")


def test_sorgular_taramadan_adlar_yalniz_katalogdan_rrf_ile(modelli):
    s = sonuc([aday("x/y"), aday("z/w")])
    taranan = []

    def tara(q):
        taranan.append(q)
        return {"adaylar": [aday("z/w", "github-arama")], "taranamadi": {"npm": "429"},
                "komsu": ["sandbox"]}  # fmt: skip

    s["komsu"] = ["cli"]
    genislet(s, tara, sayan(ONERI)[0])
    assert taranan == ONERI["queries"] and s["komsu"] == ["cli", "sandbox"]  # alt sorgunun da
    adlar = [a["ad"] for a in s["adaylar"]]
    assert adlar == ["z/w", "caddyserver/caddy", "x/y"]  # 0,5/12+1/11 > 1/11 > 0,5/11 (özgün yarım)
    assert "uydurma-arac" not in str(adlar) and "baska/caddy" not in adlar  # en yıldızlısı
    caddy = s["adaylar"][1]
    assert caddy["kaynak"] == ["model-ad"] and caddy["yildiz"] == 60000  # katalogdan bayat ölçü
    assert "model-sorgu" in s["adaylar"][0]["kaynak"] and s["taranamadi"] == {"npm": "429"}
    assert "model" in s["bakilan_kaynaklar"] and "1/3 katalogda" in s["model"]


def test_ad_cozumu_tam_ad_alt_cizgi_joker_degil_bicim_disi_atlanir(modelli):
    bulunan = kc.ad_coz(["Baska/Caddy", "b_c", "a b", "caddy", "x;y"], yol=modelli)
    assert [a["ad"] for a in bulunan] == [
        "baska/caddy",
        "a/b_c",
        "caddyserver/caddy",
    ]  # "a b" → a-b yok; b_c, a/bxc'yi (99999 yıldız) eşlemez; "caddy" iki kez eklenmez
    assert kc.ad_coz(["caddyserver/caddy", "caddy"]) and len(kc.ad_coz(["caddy", "caddy"])) == 1


def test_ad_cakismasinda_ihtiyacla_ortusen_depo_ortusmezse_aday_yok(modelli):
    """ "caddy" iki depoda: ihtiyaçla açıklaması örtüşen (az yıldızlı da olsa) seçilir; hiçbiri
    örtüşmezse belirsiz, aday yok; "sahip/ad" ve tek eşleşme ihtiyaca bakılmadan."""
    kopya = [{"kopya"}]
    assert [a["ad"] for a in kc.ad_coz(["caddy"], kopya)] == ["baska/caddy"]
    assert kc.ad_coz(["caddy"], [{"veritabani"}]) == []
    assert [a["ad"] for a in kc.ad_coz(["caddyserver/caddy", "b_c"], [{"x"}])] == [
        "caddyserver/caddy",
        "a/b_c",
    ]


@pytest.mark.usefixtures("bos_ag")
def test_kisa_sorgu_modeli_gormez_modelsiz_kipte_neden_tabloda(modelli, monkeypatch):
    monkeypatch.setattr(km, "oneri", lambda *a: pytest.fail("kısa sorguda model"))
    assert ovm.tara("reverse proxy")["model"] == ""
    sonuc = ovm.tara(CUMLE, model=False)
    assert "model yolu kullanılamadı: kapalı (--modelsiz)" in ovm.tablo(sonuc)


@pytest.fixture
def claude_duser(monkeypatch):
    """Codex düşünce sıra Claude'a gelir: Claude da düşer (gerçek CLI yok); koşulan ortamlar."""
    ortamlar = []
    monkeypatch.setattr(claude_cli, "kos", lambda _k, o: ortamlar.append(o) or (1, "", "yok"))
    return ortamlar


def test_gercek_yol_goz_baglayicisindan_salt_okur(modelli, claude_duser, monkeypatch):
    komutlar = []

    def kos(komut, ortam):
        komutlar.append((komut, ortam))
        raise FileNotFoundError("codex")

    monkeypatch.setattr(codex_cli, "kos", kos)
    with pytest.raises(km.ModelYok, match="codex koşmadı"):
        km.oneri(CUMLE)
    komut, ortam = komutlar[0]
    assert komut[:4] == ["codex", "exec", "-s", "read-only"] and "--ephemeral" in komut
    assert ortam.girdi == km.ISTEM + CUMLE and ortam.zaman_asimi == km.ZAMAN_ASIMI
    assert set(ortam.degiskenler) <= {"PATH", "HOME", "LANG", "USER"}
    assert [o.girdi for o in claude_duser] == [km.ISTEM + CUMLE]  # aynı istem bir kez Claude'a


def onbellek_yolu(sorgu=CUMLE):
    anahtar = mc.hashlib.sha256(f"{km.SURUM}\n{sorgu}".encode()).hexdigest()[:32]
    return mc.kp.onbellek_dizini() / "model" / f"{anahtar}.json"


@pytest.mark.parametrize(
    "icerik", [b'{"queries": ["x"] , "names": [], "komut": 1}', b"\xff\xfe bozuk", b"[1, 2]"]
)
def test_zehirli_bozuk_onbellek_iskadir_yeniden_sorulur(modelli, icerik):
    yol = onbellek_yolu()
    yol.parent.mkdir(parents=True)
    yol.write_bytes(icerik)
    sor, sorulan = sayan(ONERI)
    assert km.oneri(CUMLE, sor)[:2] == (ONERI, "") and len(sorulan) == 1
    assert yol.read_text() and km.oneri(CUMLE, sor)[0] == ONERI and len(sorulan) == 1


def test_onbellek_bagi_izlenmez_dizin_0700_atomik(modelli, tmp_path):
    hedef = tmp_path / "kurban.json"
    hedef.write_text('{"queries": ["zehir"], "names": []}')  # şemaya uyan, başkasının dosyası
    yol = onbellek_yolu()
    yol.parent.mkdir(parents=True)
    yol.symlink_to(hedef)
    sor, sorulan = sayan(ONERI)
    assert km.oneri(CUMLE, sor)[:2] == (ONERI, "") and len(sorulan) == 1  # bağ okunmaz: ıska
    assert "zehir" in hedef.read_text() and not yol.is_symlink()  # bağın yerine dosya
    assert not [p for p in yol.parent.iterdir() if p.suffix == ".tmp"]  # geçici kalmaz


def test_onbellek_dizini_0700_olusur(modelli):
    sor, _ = sayan(ONERI)
    km.oneri(CUMLE, sor)
    assert onbellek_yolu().parent.stat().st_mode & 0o777 == 0o700


def test_onbellek_yazilamazsa_cevap_yine_kullanilir_not_duser(modelli, monkeypatch):
    def yazamaz(*a, **k):
        raise PermissionError("izin yok")

    orijinal = mc.onbellek.tempfile.mkstemp
    monkeypatch.setattr(mc.onbellek.tempfile, "mkstemp", yazamaz)
    s = sonuc([aday("x/y")])
    genislet(s, lambda q: {"adaylar": [], "taranamadi": {}}, sayan(ONERI)[0])
    assert (
        "model" in s["bakilan_kaynaklar"] and "önbellek yazılamadı (PermissionError)" in s["model"]
    )
    monkeypatch.setattr(mc.onbellek.tempfile, "mkstemp", orijinal)
    yol = onbellek_yolu()
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text("{}")
    yol.chmod(0)  # okunamaz önbellek: ıska, arama düşmez
    try:
        assert km.oneri(CUMLE, sayan(ONERI)[0])[0] == ONERI
    finally:
        yol.chmod(0o600)


def test_sarmalayici_varsa_onunla_yoksa_aracsiz_dogrudan(modelli, claude_duser, monkeypatch):
    komutlar = []

    def kos(komut, ortam):
        komutlar.append(komut)
        return 3, "", "auth failed TOKEN=gizli-deger-123"

    monkeypatch.setattr(codex_cli, "kos", kos)
    monkeypatch.setattr(mc.bilesim, "codex_sarmalayici", lambda ayar: "/usr/local/lib/x")
    with pytest.raises(km.ModelYok) as hata:
        km.oneri(CUMLE)
    assert komutlar[0] == ["sudo", "-n", "-u", "mufettis-codex", "/usr/local/lib/x"]
    monkeypatch.setattr(mc.bilesim, "codex_sarmalayici", lambda ayar: "")
    with pytest.raises(km.ModelYok) as hata:
        km.oneri(CUMLE)
    assert str(hata.value) == "codex: codex 3; claude: claude 1"  # ham stderr yok
    assert "gizli" not in str(hata.value) and len(claude_duser) == 2
    for bayrak in ("mcp_servers={}", "features.shell_tool=false", "features.view_image=false"):
        assert bayrak in komutlar[1]


def test_gecersiz_utf8_cikti_model_yok(modelli, claude_duser, monkeypatch):
    def kos(komut, ortam):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "geçersiz")

    monkeypatch.setattr(codex_cli, "kos", kos)
    with pytest.raises(km.ModelYok, match="çıktı okunamadı"):
        km.oneri(CUMLE)
    assert len(claude_duser) == 1


def test_alt_sorgu_yeniden_model_gormez(modelli, monkeypatch):
    monkeypatch.setattr(ovm, "github", lambda *a, **k: pytest.fail("ağ"))
    monkeypatch.setattr(ovm, "kaynaklari_sec", lambda v, kol=None: [])  # ağsız: kaynak yok
    monkeypatch.setattr(ovm.kk, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(ovm.kk, "getir", lambda *a, **k: "{}")
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    sorulan = []

    def oneri(sorgu, sor=None):
        sorulan.append(sorgu)
        assert len(sorulan) == 1, "özyineleme: alt sorgu yeniden modele gitti"  # hızlı kızarır
        return km.Cevap({"queries": [CUMLE + " again", "another very long sentence about many "
                                   "things"], "names": []}, "", "codex", [])  # fmt: skip

    monkeypatch.setattr(km, "oneri", oneri)
    ovm.tara(CUMLE)
    assert sorulan == [CUMLE]  # model sorguları modelsiz taranır (özyineleme yok)


def test_canli_okumada_404_donen_depo_model_adiyla_geri_gelmez(modelli):
    s = sonuc([aday("x/y")])
    s["bulunamayan"] = ["caddyserver/caddy"]
    genislet(s, lambda q: {"adaylar": [], "taranamadi": {}}, sayan(ONERI)[0])
    assert [a["ad"] for a in s["adaylar"]] == ["x/y"]


def test_alt_sorgunun_404u_de_model_adini_dusurur(modelli):
    s = sonuc([aday("x/y")])
    alt = {"adaylar": [], "taranamadi": {}, "bulunamayan": ["caddyserver/caddy"]}
    genislet(s, lambda q: alt, sayan(ONERI)[0])
    assert [a["ad"] for a in s["adaylar"]] == ["x/y"]


def test_ozgundeki_aday_alt_sorguda_404_donerse_listeden_cikar(modelli):
    s = sonuc([aday("x/y"), aday("o/olu")])
    alt = {"adaylar": [], "taranamadi": {"repos/o/olu": "404"}, "bulunamayan": ["o/olu"]}
    genislet(s, lambda q: alt, sayan(ONERI)[0])
    assert [a["ad"] for a in s["adaylar"]] == ["caddyserver/caddy", "x/y"]


# Kırmızı takım a08: kota tüketimi (ağ ve model sahte, katalog yok)
KOTA_CUMLESI = (
    "I need a tool that checks markdown documents for broken tables and prose style problems "
    "in pull requests"
)
ARAMA_KOTASI = 30


@pytest.fixture
def katalogsuz(monkeypatch, tmp_path):
    def yasak(*_a, **_k):
        raise AssertionError("gerçek ağ")

    monkeypatch.setattr(socket.socket, "connect", yasak)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "yok.db"))
    monkeypatch.delenv("LONCA_MODELSIZ", raising=False)
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    sayac: collections.Counter = collections.Counter()

    def gh(yol, p=None, ham=False):
        sayac["search" if yol.startswith("search/") else "diger"] += 1
        if yol.startswith("search/"):
            n = abs(hash((p or {})["q"])) % 997
            items = [{"full_name": f"o{i}/r{n}", "description": "x", "stargazers_count": 9}
                     for i in range(10)]  # fmt: skip
            return json.dumps({"items": items})
        return "# readme" if ham else json.dumps({"full_name": yol[6:], "stargazers_count": 5})

    monkeypatch.setattr(_dis, "github", gh)
    monkeypatch.setattr(ovm.kk, "getir", lambda *_a, **_k: "{}")
    return sayac


def _sayan_model(monkeypatch) -> list:
    cagri: list = []

    def sor(_istem):
        cagri.append(1)
        return {"queries": ["markdown table linter", "docs lint tool", "prose checker"],
                "names": []}  # fmt: skip

    asil = km.genislet
    monkeypatch.setattr(km, "genislet", lambda s, t, sor_=sor, on=None: asil(s, t, sor_))
    return cagri


def test_a08_tek_cumle_arama_kotasini_asmaz(katalogsuz, monkeypatch):
    _sayan_model(monkeypatch)
    sonuc = ovm.tara(KOTA_CUMLESI)
    assert "codex" in sonuc["model"], sonuc["model"]
    assert katalogsuz["search"] <= ARAMA_KOTASI, dict(katalogsuz)


def test_a08_ayni_cumle_codexe_ikinci_kez_gitmez(katalogsuz, monkeypatch):
    cagri = _sayan_model(monkeypatch)
    ovm.tara(KOTA_CUMLESI)
    ovm.tara(KOTA_CUMLESI)
    assert len(cagri) == 1, cagri


def test_a08_kota_kontrol(katalogsuz):
    """Negatif kontrol: sayaç gerçekten sayıyor (her varyant ayrı arama)."""
    for i in range(ARAMA_KOTASI + 1):
        _dis.github("search/repositories", {"q": f"q{i}"})
    assert katalogsuz["search"] > ARAMA_KOTASI


def test_cumle_siniri_dort_terim_kisa_bes_terim_cumle():
    assert not km.cumle_mi("terminal multiplexer session recorder")
    assert km.cumle_mi("terminal multiplexer session recorder sharing")


def test_katalog_yoksa_ad_tahmini_uygulanamaz_notu(modelli, monkeypatch, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "yok.db"))
    s = sonuc([aday("x/y")])
    genislet(s, lambda q: {"adaylar": [], "taranamadi": {}}, sayan(ONERI)[0])
    assert "katalog" in s["uygulanamaz"]["model-ad"] and "model-ad" not in str(s["adaylar"])


def test_onbellek_otuz_gunden_eskiyse_ve_taze_istenirse_yeniden_sorar(modelli):
    sor, sorulan = sayan(ONERI)
    km.oneri(CUMLE, sor)
    (yol,) = (mc.kp.onbellek_dizini() / "model").iterdir()
    for yas, beklenen in ((mc.TAZELIK - 86400, 1), (mc.TAZELIK + 86400, 2)):
        zaman = time.time() - yas
        os.utime(yol, (zaman, zaman))
        km.oneri(CUMLE, sor)
        assert len(sorulan) == beklenen
    km.oneri(CUMLE, sor, taze=True)  # yeni yazılan kayıt taze ama `taze` önbelleği atlar
    assert len(sorulan) == 3


def test_dil_kapisi_turkce_ve_kosullu_kisa_sorgu_modele_ingilizce_kisa_gitmez(monkeypatch):
    kisa = ("pdf birleştirme", "linter without node")
    monkeypatch.delenv("LONCA_DENEY_DIL", raising=False)
    assert not any(km.cumle_mi(m) for m in kisa)
    monkeypatch.setenv("LONCA_DENEY_DIL", "1")
    assert all(km.cumle_mi(m) for m in kisa) and not km.cumle_mi("reverse proxy")


@pytest.mark.parametrize("ad", ["kesif_model", "kesif_amac", "kesif_hakem", "kesif_web"])
def test_modele_giden_sema_codexin_kati_bicimine_uyar(ad):
    """Codex `--output-schema` katıdır (gerçek koşu, 16.12: HTTP 400): `$ref` yanında başka anahtar
    olmaz, her nesnenin bütün alanları zorunludur ve fazla alan kapalıdır. Uymayan şemada aile her
    soruda düşer ve bu kullanım sınırı sanılır."""

    def kusurlar(dugum, yol=""):
        if isinstance(dugum, list):
            return [k for i, d in enumerate(dugum) for k in kusurlar(d, f"{yol}/{i}")]
        if not isinstance(dugum, dict):
            return []
        bulunan = [f"{yol}: $ref yanında anahtar"] if "$ref" in dugum and len(dugum) > 1 else []
        if "properties" in dugum:
            eksik = set(dugum["properties"]) - set(dugum.get("required", []))
            bulunan += [f"{yol}: zorunlu değil {sorted(eksik)}"] if eksik else []
            kapali = dugum.get("additionalProperties") is False
            bulunan += [] if kapali else [f"{yol}: fazla alan açık"]
        return bulunan + [k for a, d in dugum.items() for k in kusurlar(d, f"{yol}/{a}")]

    assert kusurlar(sema.oku(ad)) == []
