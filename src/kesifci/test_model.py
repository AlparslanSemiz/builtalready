"""Keşifçi'nin model yolu (gerçek CLI çağrılmaz; sahte `sor`): öneri önbellekten ikinci kez modeli
çağırmaz, şema dışı cevap reddedilir, model yoksa liste aynen kalır ve neden yazılır; sorgular
tarama hattından, adlar yalnız katalogdan geçer (uydurma ad aday olmaz); kısa sorgu model görmez."""

import pytest

from omurga import kesif_katalog as kc
from omurga import kesif_katalog_kur as kur
from omurga import kesif_model as km
from omurga import once_var_mi as ovm
from omurga.baglayicilar import codex_cli

CUMLE = "I need a web server that sits in front of my apps and gets TLS certificates on its own"
ONERI = {"queries": ["reverse proxy automatic https"], "names": ["caddy", "uydurma-arac", "../x"]}
SATIRLAR = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "caddyserver/caddy", "web server", "https", 60000, "apache-2.0", "Go", "2026-12-01", 0),
    (2, "baska/caddy", "kopya", None, 50, "mit", "Go", "2026-01-01", 0),
    (3, "a/b_c", "alt çizgili", None, 10, "mit", "Go", "2026-01-01", 0),
    (4, "a/bxc", "benzer ad", None, 99999, "mit", "Go", "2026-01-01", 0),
]


@pytest.fixture
def modelli(monkeypatch, tmp_path):
    """Model yolu açık (conftest kapatır), önbellek ve katalog geçici dizinde."""
    monkeypatch.delenv("LONCA_MODELSIZ")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "onbellek"))
    katalog = tmp_path / "katalog.db"
    kur.yaz(katalog, SATIRLAR, {}, {"kaynak": kc.ATIF})
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    return katalog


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
    assert km.oneri(CUMLE, sor) == ONERI and km.oneri(CUMLE, sor) == ONERI
    assert len(sorulan) == 1 and sorulan[0] == km.ISTEM + CUMLE  # istemde yalnız ihtiyaç
    km.oneri(CUMLE + " too", sor)
    assert len(sorulan) == 2  # başka metin: başka önbellek anahtarı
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


def aday(ad, kaynak="hn"):
    return {"ad": ad, "link": f"https://github.com/{ad}", "yildiz": 1, "kaynak": [kaynak]}


def test_model_yoksa_liste_aynen_neden_yazilir(modelli):
    s = sonuc([aday("x/y")])
    sor, _ = sayan(km.ModelYok("codex koşmadı: [Errno 2] No such file or directory: 'codex'"))
    km.genislet(s, lambda q: pytest.fail("model yokken ek tarama"), sor)
    assert [a["ad"] for a in s["adaylar"]] == ["x/y"] and "model" not in s["bakilan_kaynaklar"]
    assert s["model"].startswith("model yolu kullanılamadı: codex koşmadı")


def test_sorgular_taramadan_adlar_yalniz_katalogdan_rrf_ile(modelli):
    s = sonuc([aday("x/y"), aday("z/w")])
    taranan = []

    def tara(q):
        taranan.append(q)
        return {"adaylar": [aday("z/w", "github-arama")], "taranamadi": {"npm": "429"}}

    km.genislet(s, tara, sayan(ONERI)[0])
    assert taranan == ONERI["queries"]
    adlar = [a["ad"] for a in s["adaylar"]]
    assert adlar == ["z/w", "x/y", "caddyserver/caddy"]  # 1/12+1/11 > 1/11 > 1/11 (eşitte özgün)
    assert "uydurma-arac" not in str(adlar) and "baska/caddy" not in adlar  # en yıldızlısı
    caddy = s["adaylar"][2]
    assert caddy["kaynak"] == ["model-ad"] and caddy["yildiz"] == 60000  # katalogdan bayat ölçü
    assert "model-sorgu" in s["adaylar"][0]["kaynak"] and s["taranamadi"] == {"npm": "429"}
    assert "model" in s["bakilan_kaynaklar"] and "1/3 katalogda" in s["model"]


def test_ad_cozumu_tam_ad_alt_cizgi_joker_degil_bicim_disi_atlanir(modelli):
    bulunan = kc.ad_coz(["Baska/Caddy", "b_c", "a b", "caddy", "x;y"], modelli)
    assert [a["ad"] for a in bulunan] == [
        "baska/caddy",
        "a/b_c",
        "caddyserver/caddy",
    ]  # "a b" → a-b yok; b_c, a/bxc'yi (99999 yıldız) eşlemez; "caddy" iki kez eklenmez
    assert kc.ad_coz(["caddyserver/caddy", "caddy"]) and len(kc.ad_coz(["caddy", "caddy"])) == 1


def test_kisa_sorgu_modeli_gormez_modelsiz_kipte_neden_tabloda(modelli, monkeypatch):
    monkeypatch.setattr(ovm.kk, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(ovm.kk, "getir", lambda *a, **k: "{}")
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    monkeypatch.setattr(km, "oneri", lambda *a: pytest.fail("kısa sorguda model"))
    assert ovm.tara("reverse proxy")["model"] == ""
    sonuc = ovm.tara(CUMLE, model=False)
    assert "model yolu kullanılamadı: kapalı (--modelsiz)" in ovm.tablo(sonuc)


def test_gercek_yol_goz_baglayicisindan_salt_okur(modelli, monkeypatch):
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
