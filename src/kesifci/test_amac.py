"""Amaç belirtimi (T1-T3; sahte model, ağsız): tek çağrı belirtimi de verir, istenmeyen hiçbir
arama sorgusuna girmez, ad tahmini "sahip/ad"; çağıran amacı komut satırından ya da JSON'dan
verir (aynı şema, her koşul "girdi"); varsayım tablonun üstünde ve JSON'da; kapalıyken eski yol."""

import io
import json

import pytest

from omurga.kesif import amac
from omurga.kesif import model as km
from omurga.kesif import once_var_mi as ovm
from omurga.kesif.test_model import CUMLE, aday, sayan, sonuc

CEVAP = {
    "is": "Serve apps behind a reverse proxy with automatic TLS.",
    "bicim": {"deger": "servis", "kaynak": "varsayim"},
    "dil": {"deger": "", "kaynak": "varsayim"},
    "ortam": {"deger": "", "kaynak": "varsayim"},
    "must": [{"metin": "automatic TLS certificates", "kaynak": "girdi"}],
    "must_not": [{"metin": "nginx", "kaynak": "girdi"}],
    "anchors": [],
    "queries": ["reverse proxy automatic https", "nginx alternative proxy"],
    "names": ["caddyserver/caddy", "caddy", "yanlis/caddy"],
}


@pytest.fixture
def amacli(modelli, monkeypatch):
    monkeypatch.setenv(amac.ANAHTAR, "1")
    return modelli


def test_tek_cagri_belirtim_sahip_ad_disi_ad_duser_eski_bicim_reddedilir(amacli):
    sor, sorulan = sayan(CEVAP)
    o = km.oneri(CUMLE, sor).veri
    assert len(sorulan) == 1 and sorulan[0].startswith(amac.ISTEM) and CUMLE in sorulan[0]
    assert o["names"] == ["caddyserver/caddy", "yanlis/caddy"]  # "caddy" sahip/ad değil: düşer
    with pytest.raises(km.ModelYok, match="şemaya"):
        km.oneri(CUMLE + "!", sayan({"queries": [], "names": []})[0])


def test_istenmeyen_hicbir_aramaya_girmez_belirtim_sonucta(amacli):
    taranan = []

    def tara(q):
        taranan.append(q)
        return sonuc([]) | {"aranan": q}

    cumle = "a reverse proxy without nginx that gets TLS certificates on its own"
    s = km.genislet(cumle, tara, sayan(CEVAP)[0])
    assert taranan[0] == "a reverse proxy that gets TLS certificates on its own"
    assert not any("nginx" in q.lower() for q in taranan) and s["aranan"] == cumle
    assert s["sorgular"] == ["reverse proxy automatic https", "alternative proxy"]
    assert s["amac"]["must_not"] == CEVAP["must_not"]
    assert s["ad_tahmini"]["bulunan"] == ["caddyserver/caddy"]  # yanlis/caddy → caddy (tek)
    assert (
        s["varsayimlar"][0]["alan"] == "is"
        and {"alan": "bicim", "metin": "servis"} in (s["varsayimlar"])
    )


def test_kapaliyken_eski_istem_ve_amac_alani_yok(modelli, monkeypatch):
    monkeypatch.delenv(amac.ANAHTAR, raising=False)
    sor, sorulan = sayan({"queries": ["reverse proxy"], "names": ["caddy"]})
    s = km.genislet(CUMLE, lambda q: sonuc([aday("x/y")]) | {"aranan": q}, sor)
    assert sorulan == [km.ISTEM + CUMLE]
    assert not {"amac", "varsayimlar", "ad_tahmini", "sorgular"} & set(s)


def test_cagiranin_amaci_istemde_ezer_girdi_model_dusse_de_gecerli(modelli):
    girdi = amac.girdi_coz({"is": "Proxy.", "must_not": ["Traefik"], "bicim": "cli"})
    sor, sorulan = sayan(CEVAP)
    s = km.genislet(CUMLE, lambda q: sonuc([]) | {"aranan": q}, sor, km.Hazir(None, girdi))
    assert '"must_not": [{"metin": "Traefik", "kaynak": "girdi"}]' in sorulan[0]
    assert s["amac"]["bicim"] == {"deger": "cli", "kaynak": "girdi"}
    assert [k["metin"] for k in s["amac"]["must_not"]] == ["Traefik", "nginx"]
    assert s["varsayimlar"] == []  # iş, biçim, koşullar çağırandan ya da metinden
    taranan = []
    s = km.genislet(
        "proxy without traefik for my many small apps", lambda q: taranan.append(q) or sonuc([]),
        sayan(km.ModelYok("codex 3"))[0], km.Hazir(None, girdi),
    )  # fmt: skip
    assert taranan == ["proxy for my many small apps"] and s["amac"]["must_not"][0]["kaynak"] == (
        "girdi"
    )


def test_girdi_semayla_denetlenir():
    assert amac.girdi_coz({"must": ["a"]})["must"] == [{"metin": "a", "kaynak": "girdi"}]
    for kotu in ({"bicim": "roket"}, {"must": [3]}, {"kim_icin": "x"}, {"must": ["a\x00"]}):
        with pytest.raises(ValueError, match=r"şema|bilinmeyen"):
            amac.girdi_coz(kotu)
    with pytest.raises(TypeError):
        amac.girdi_coz(["liste"])


def _komut(monkeypatch, argv, stdin=""):
    alinan = []

    def tara(sorgu, kol=None, **ek):
        alinan.append((sorgu, ek.get("model", True)))
        return {"aranan": sorgu, "kayitta": [], "bakilan_kaynaklar": ["hn"], "taranamadi": {},
                "adaylar": [], "varsayimlar": [{"alan": "dil", "metin": "Go"}]}  # fmt: skip

    monkeypatch.setattr(ovm, "tara", tara)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin.encode())))
    ovm.main(argv)
    return alinan


def test_komut_satiri_amac_kisit_haric_json_ve_stdin(monkeypatch, tmp_path, capsys):
    argv = ["--amac", "markdown linter", "--kisit", "a", "--kisit", "b", "--haric", "node"]
    ((sorgu, model),) = _komut(monkeypatch, [*argv, "--modelsiz"])
    assert sorgu == "markdown linter" and model.kapali and model.oneri is None
    assert [k["metin"] for k in model.girdi["must"]] == ["a", "b"]
    assert model.girdi["must_not"] == [{"metin": "node", "kaynak": "girdi"}]
    assert "Varsayım: dil: Go" in capsys.readouterr().out
    dosya = tmp_path / "amac.json"
    dosya.write_text(json.dumps({"is": "x y", "must": ["c"]}), encoding="utf-8")
    ((_, model),) = _komut(monkeypatch, ["markdown linter", "--ihtiyac-json", str(dosya), "--json"])
    assert model.girdi["must"][0]["metin"] == "c" and not model.kapali
    assert json.loads(capsys.readouterr().out)["varsayimlar"] == [{"alan": "dil", "metin": "Go"}]
    ((sorgu, model),) = _komut(monkeypatch, ["--ihtiyac-json", "-"], '{"is": "pdf merge tool"}')
    assert sorgu == "pdf merge tool" and model.girdi["is"] == "pdf merge tool"
    assert _komut(monkeypatch, ["markdown linter"]) == [("markdown linter", True)]


@pytest.mark.parametrize(
    "argv",
    [["x y", "--ihtiyac-json", "-", "--kisit", "a"], ["x y", "--ihtiyac-json", "-"],
     ["--bicim", "roket", "x y"], ["--kisit", "a"]],
)  # fmt: skip
def test_komut_satiri_bicim_disi_amac_cikis_2(monkeypatch, argv):
    with pytest.raises(SystemExit) as cikis:
        _komut(monkeypatch, argv, '{"must": [1]}')
    assert cikis.value.code == 2


def test_modelsiz_tarama_da_istenmeyeni_aramaz_belirtimi_yazar(bos_ag, monkeypatch):
    taranan = []
    asil = ovm._tara
    monkeypatch.setattr(ovm, "_tara", lambda v, q, *a: taranan.append(q) or asil(v, q, *a))
    girdi = amac.girdi_coz({"must_not": ["docker"]})
    s = ovm.tara("disk usage without docker", model=km.Hazir(None, girdi, kapali=True))
    assert taranan == ["disk usage"] and s["aranan"] == "disk usage without docker"
    assert s["amac"]["must_not"] == girdi["must_not"] and "model" not in s["bakilan_kaynaklar"]


def test_sahibi_tutmayan_ad_depo_adiyla_cozulur_yalniz_amacta(modelli):
    assert [a["ad"] for a in amac.ad_coz(["yanlis/caddy"], [], True)] == ["caddyserver/caddy"]
    assert amac.ad_coz(["yanlis/caddy"], []) == []  # kapalıyken eski çözüm


def test_belirtim_ve_hakem_derinde_acik_hizlida_kapali_anahtar_ikisini_de_yonetir(
    bos_ag, monkeypatch
):
    cagrilan = []
    monkeypatch.setattr(ovm.hakem, "degerlendir", lambda s, derin: cagrilan.append(derin))
    monkeypatch.setattr(km, "genislet", lambda sorgu, tek, on: tek(sorgu))
    durumlar = (
        (None, False, False, False),  # hakem deneysel: derin kendiliğinden açmaz
        (None, True, False, True),
        ("1", False, True, True),
        ("0", True, False, False),
    )
    for anahtar, derinde, hizli, derin in durumlar:
        monkeypatch.setattr(amac, "DERINDE", derinde)
        monkeypatch.delenv(amac.ANAHTAR, raising=False)
        if anahtar:
            monkeypatch.setenv(amac.ANAHTAR, anahtar)
        for istenen, acik in ((False, hizli), (True, derin)):
            cagrilan.clear()
            ovm.tara("pdf merge tool", model=km.Hazir(derin=istenen))
            assert (amac.acik(istenen), bool(cagrilan)) == (acik, acik), (anahtar, istenen)


def test_ihtiyac_json_ozel_secenekle_birlikte_verilmez_bozuk_json_cikis_2(monkeypatch, capsys):
    with pytest.raises(SystemExit) as cikis:  # geçerli JSON, ama --kisit ile birlikte
        _komut(monkeypatch, ["x y", "--ihtiyac-json", "-", "--kisit", "a"], '{"is": "x y"}')
    assert cikis.value.code == 2 and "birlikte verilmez" in capsys.readouterr().err
    with pytest.raises(SystemExit) as cikis:  # bozuk JSON (Taranamadi) da komut satırı hatası
        _komut(monkeypatch, ["x y", "--ihtiyac-json", "-"], "{bozuk")
    assert cikis.value.code == 2 and "okunamadı" in capsys.readouterr().err


def test_ihtiyac_json_yalniz_normal_dosya_64_kb_alan_adi_yazilmaz(monkeypatch, tmp_path, capsys):
    buyuk = tmp_path / "b.json"
    buyuk.write_text('{"is": "' + "x" * amac.JSON_AZAMI + '"}', encoding="utf-8")
    for yol in (str(buyuk), str(tmp_path)):  # tavanı aşan dosya; dizin (normal dosya değil)
        with pytest.raises(SystemExit):
            _komut(monkeypatch, ["x y", "--ihtiyac-json", yol])
        assert "64 KB" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        _komut(monkeypatch, ["x y", "--ihtiyac-json", "-"], "x" * (amac.JSON_AZAMI + 5))
    assert "64 KB" in capsys.readouterr().err
    akis = io.BytesIO(("ş" * amac.JSON_AZAMI).encode())  # stdin sınırı harf değil bayt sayar
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(akis))
    with pytest.raises(ValueError, match="64 KB"):
        amac._json("-")
    assert akis.tell() == amac.JSON_AZAMI + 1
    with pytest.raises(ValueError, match="bilinmeyen alan: 2") as hata:
        amac.girdi_coz({"gizli_alan": 1, "baska": 2})
    assert "gizli" not in str(hata.value)


def test_cagiranin_fark_etmez_bicimi_modelin_varsayimini_ezer():
    g = amac.girdi_coz({"bicim": "fark_etmez"})
    b = amac.kam.birlestir(CEVAP, g)
    assert b["bicim"] == {"deger": "fark_etmez", "kaynak": "girdi"}
    assert not any(v["alan"] == "bicim" for v in amac.kam.varsayimlar(b))
    assert amac.kam.BICIM_METNI["servis"] not in str(amac.kam.kosullar(b))


def test_birlesik_kosullar_sigdirilir_cagiraninki_kesilmez(monkeypatch):
    g = amac.girdi_coz({"must": [f"g{i}" for i in range(6)]})
    model = CEVAP | {"must": [{"metin": f"m{i}", "kaynak": "varsayim"} for i in range(5)],
                     "names": ["caddyserver/caddy"]}  # fmt: skip
    sonuc_: dict = {}
    a = amac.yaz(sonuc_, amac.kam.birlestir(model, g), g)
    assert [k["metin"] for k in a["must"]] == [*(f"g{i}" for i in range(6)), "m0", "m1"]
    assert {"alan": "not", "metin": "modelin 3 koşulu sınırdan düştü"} in sonuc_["varsayimlar"]
    with pytest.raises(ValueError, match="en çok 8"):  # çağıranın kendisi tavanı aşarsa
        amac.girdi_coz({"must": [f"g{i}" for i in range(9)]})


def test_modelin_girdi_isaretli_kosullari_da_sondan_duser_cokme_yok(modelli):
    """Denetim bulgusu: 4 `--kisit` ve modelin "girdi" işaretlediği 5 koşul şema sınırını aşıp
    `ValueError` ile çöküyordu. Kesilmeyen yalnız çağıranın koşullarıdır."""
    girdi = amac.girdi_coz({"must": [f"g{i}" for i in range(4)]})
    cevap = CEVAP | {"must": [{"metin": f"m{i}", "kaynak": "girdi"} for i in range(5)]}
    s = km.genislet(CUMLE, lambda q: sonuc([]) | {"aranan": q}, sayan(cevap)[0],
                    km.Hazir(None, girdi))  # fmt: skip
    assert [k["metin"] for k in s["amac"]["must"]] == [*(f"g{i}" for i in range(4)),
                                                       *(f"m{i}" for i in range(4))]  # fmt: skip
    assert {"alan": "not", "metin": "modelin 1 koşulu sınırdan düştü"} in s["varsayimlar"]


def test_yaz_sema_hatasinda_cokmez_cagiranin_amacina_doner():
    girdi = amac.girdi_coz({"must": ["g"]})
    s: dict = {}
    a = amac.yaz(s, amac.kam.birlestir({"is": "bozuk\x00"}, girdi), girdi)
    assert a["is"] == "" and a["must"] == girdi["must"]
    assert s["varsayimlar"][-1] == {
        "alan": "not",
        "metin": "birleşik amaç şemaya uymadı; modelinki atıldı",
    }


def test_cagiranin_kosullari_sinira_sigmazsa_cikis_2_acik_ileti(monkeypatch, capsys):
    with pytest.raises(SystemExit) as cikis:
        _komut(monkeypatch, ["x y", *[a for i in range(9) for a in ("--kisit", f"k{i}")]])
    assert cikis.value.code == 2 and "must: en çok 8 koşul (9 verildi)" in capsys.readouterr().err


def test_derin_kosuda_model_belirtimi_de_verir_hizlida_vermez(modelli, monkeypatch):
    """`tara` → `genislet` → `oneri` yolu: hakem açıkken derin koşu belirtim şemasını ister."""
    monkeypatch.setattr(amac, "DERINDE", True)
    monkeypatch.delenv(amac.ANAHTAR, raising=False)
    semalar = []

    def ailece(aileler, soru, sor, taze):
        semalar.append(soru("codex").sema)
        raise km.ModelYok("yalnız şema")

    monkeypatch.setattr(km.mc, "ailece", ailece)
    for derin in (False, True):
        km.genislet(CUMLE, lambda q: {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": [],
                                      "aranan": q}, on=km.Hazir(derin=derin))  # fmt: skip
    assert semalar == ["kesif_model", "kesif_amac"]
