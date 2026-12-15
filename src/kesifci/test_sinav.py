"""Kalıcı sınav komutu (ağsız, sahte `tara`): varsayılan çıktı ve geçmiş yalnız sayı, karma ve soru
numarası taşır; kısa sorgu iki kipte bir kez taranır; fark aynı sınavın (içerik karması) son
koşusuyla, model durumu farklıysa model açık kollar karşılaştırılmaz; bozuk, bağ ya da yazılamaz
geçmiş sonucu engellemez; GitHub önbelleği bağı izlemez, hatayı saklamaz."""

import hashlib
import json
import os
import time

import pytest

from omurga.kesif import _dis, onbellek, sinav
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Taranamadi
from omurga.kesif.kurallar import temel

CUMLE = "I need a secret tool that does many different useful things for me"
SINAV = f"""
[[ihtiyac]]
kisa = "gizli kisa"
cumle = "{CUMLE}"
kabul = ["sahip/dogru"]
zorluk = "zor"
"""
GIZLI = ("gizli", "secret", "sahip/dogru")


def sahte_tara(bulunan=(), model="", cagrilar=None):
    def tara(metin, acik):
        if cagrilar is not None:
            cagrilar.append((metin, acik))
        adaylar = [temel.bos_aday("x/y", "")]
        if metin in bulunan:
            adaylar.append(temel.bos_aday("sahip/dogru", ""))
        durum = model if acik else ""
        return {"adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": {}, "model": durum}

    return tara


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    """Geçmiş geçici dizinde, commit sabit; sınav dosyası yazılmış."""
    monkeypatch.setenv("LONCA_SINAV_GECMIS", str(tmp_path / "gecmis.jsonl"))
    monkeypatch.setattr(sinav, "_commit", lambda: "abc1234")
    (tmp_path / "s.toml").write_text(SINAV, encoding="utf-8")
    return tmp_path


def test_sinav_metin_basmaz_kisa_bir_kez_gecmis_ve_fark(ortam, capsys):
    cagrilar = []
    sinav.kos(ortam / "s.toml", sahte_tara({"gizli kisa"}, cagrilar=cagrilar))
    cikti = capsys.readouterr().out
    assert "önceki koşusu yok" in cikti and "| kisa-kapali | 1/1 | 1/1 | 0 |" in cikti
    assert "| cumle-acik | 0/1 | 0/1 | 0 |" in cikti and "| 1 | zor | 2* | 2* | - | - |" in cikti
    assert "Model yolu: açık" in cikti and not any(g in cikti for g in GIZLI)
    assert [m for _, m in cagrilar] == [False, False, True]  # kısa sorgu iki kipte tek tarama
    sinav.kos(ortam / "s.toml", sahte_tara({"gizli kisa", CUMLE}), sinav.Ayar(ayrinti=True))
    cikti = capsys.readouterr().out
    assert "| cumle-kapali | 1/1 (+1) | 1/1 (+1) | 0 (=) |" in cikti and "gizli kisa" in cikti
    gecmis = (ortam / "gecmis.jsonl").read_text(encoding="utf-8")
    assert len(gecmis.splitlines()) == 2 and not any(g in gecmis for g in GIZLI)
    assert json.loads(gecmis.splitlines()[0])["model"] == {
        "acik": True,
        "kullanildi": 0,
        "dustu": 0,
    }


def test_model_durumu_farkli_kosu_model_kollarini_karsilastirmaz(ortam, capsys):
    sinav.kos(ortam / "s.toml", sahte_tara(model="model yolu (codex): 2 sorgu"))
    sinav.kos(ortam / "s.toml", sahte_tara(model="model yolu kullanılamadı: codex yok"))
    cikti = capsys.readouterr().out.split("Sınav ")[2]
    assert "AMA HİÇ KULLANILAMADI" in cikti and "model açık kollar karşılaştırılamaz" in cikti
    assert "| cumle-acik | 0/1 | 0/1 | 0 |" in cikti and "| cumle-kapali | 0/1 (=)" in cikti
    kayitlar = [json.loads(s) for s in (ortam / "gecmis.jsonl").read_text().splitlines()]
    assert [k["model"]["dustu"] for k in kayitlar] == [0, 1]


def test_fark_ayni_icerigin_son_kosusuyla(ortam, capsys):
    """Başka sınavın kaydı karışmaz; yol değil içerik karması; ilk değil son kayıt."""
    (ortam / "b.toml").write_text(SINAV.replace("gizli kisa", "baska"), encoding="utf-8")
    (ortam / "kopya.toml").write_text(SINAV, encoding="utf-8")
    sinav.kos(ortam / "s.toml", sahte_tara())
    sinav.kos(ortam / "b.toml", sahte_tara({"baska"}))
    assert capsys.readouterr().out.count("önceki koşusu yok") == 2
    sinav.kos(ortam / "kopya.toml", sahte_tara({"gizli kisa"}))
    assert "| kisa-kapali | 1/1 (+1)" in capsys.readouterr().out
    sinav.kos(ortam / "s.toml", sahte_tara())
    assert "| kisa-kapali | 0/1 (-1)" in capsys.readouterr().out


def test_modelsiz_yalniz_kapali_kollar(ortam, capsys):
    cagrilar = []
    sinav.kos(ortam / "s.toml", sahte_tara(cagrilar=cagrilar), sinav.Ayar(model=False))
    cikti = capsys.readouterr().out
    assert {m for _, m in cagrilar} == {False} and "acik" not in cikti and "kapalı" in cikti


@pytest.mark.parametrize(
    "gecmis", [b"\xff\xfe bozuk\n", b'{"sinav": "OZET", "sayilar": {"x": 1}}\n{bozuk\n']
)
def test_bozuk_gecmis_sonucu_engellemez(ortam, capsys, gecmis):
    ozet = hashlib.sha256(SINAV.encode()).hexdigest()[:16]
    (ortam / "gecmis.jsonl").write_bytes(gecmis.replace(b"OZET", ozet.encode()))
    sinav.kos(ortam / "s.toml", sahte_tara())
    assert "| kisa-kapali | 0/1" in capsys.readouterr().out  # eksik tarih ve commit: "?"


def test_gecmis_bagi_izlenmez_yazilamayan_gecmis_not_olur(ortam, monkeypatch, capsys):
    hedef = ortam / "hedef.txt"
    hedef.write_text("dokunulmaz\n", encoding="utf-8")
    (ortam / "gecmis.jsonl").symlink_to(hedef)
    sinav.kos(ortam / "s.toml", sahte_tara())
    assert "geçmişe yazılamadı" in capsys.readouterr().out
    assert hedef.read_text(encoding="utf-8") == "dokunulmaz\n"
    monkeypatch.setenv("LONCA_SINAV_GECMIS", str(ortam))  # dizin
    sinav.kos(ortam / "s.toml", sahte_tara())
    cikti = capsys.readouterr().out
    assert "| kisa-kapali | 0/1" in cikti and "geçmişe yazılamadı" in cikti


def test_commit_kirli_eki(monkeypatch):
    def calistir(durum):
        return lambda komut, *_: "abc1234\n" if "rev-parse" in komut else durum

    monkeypatch.setattr(sinav, "calistir", calistir(" M omurga/x.py\n"))
    assert sinav._commit() == "abc1234-kirli"  # iç yardımcı doğrudan sınanır
    monkeypatch.setattr(sinav, "calistir", calistir(""))
    assert sinav._commit() == "abc1234"


def test_github_onbellegi_bagi_izlemez_hatayi_saklamaz(tmp_path, monkeypatch):
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append(yol)
        if yol == "kopuk":
            raise Taranamadi("ağ yok")
        return f"{yol}:{parametre}:{ham}"

    monkeypatch.setattr(_dis, "github", github)
    with onbellek.acik(tmp_path / "gh") as sayac:
        assert (
            onbellek.github("a", {"q": 1}) == onbellek.github("a", {"q": 1}) == "a:{'q': 1}:False"
        )
        for _ in range(2):
            with pytest.raises(Taranamadi):
                onbellek.github("kopuk")
        (kayit,) = (tmp_path / "gh").iterdir()
        (sahte := tmp_path / "sahte").write_text("SAHTE", encoding="utf-8")
        kayit.unlink()
        kayit.symlink_to(sahte)
        assert onbellek.github("a", {"q": 1}) != "SAHTE"
    assert cagri == ["a", "kopuk", "kopuk", "a"] and sayac["disk"] == 1
    (tmp_path / "dosya").write_text("", encoding="utf-8")
    with onbellek.acik(tmp_path / "dosya" / "alt") as sayac:  # dizin açılamaz: ölümcül değil
        assert onbellek.github("b") == "b:None:False" and sayac["yazilamadi"] == 1
    onbellek.github("a", {"q": 1})  # blok dışında önbellek kapalı: yine ağa gider
    assert cagri[-1] == "a" and len(cagri) == 6


def test_komut_katmani_modelsiz_bayragi_ayara_ve_taraya_gecer(monkeypatch):
    """`once-var-mi --sinav <dosya> [--modelsiz]`: bayrak `Ayar.model`'e, kipin model durumu
    `tara`ya gider (sahte `kos` ve `tara`)."""
    alinan, taranan = [], []
    monkeypatch.setattr(ovm.sinav, "kos", lambda yol, tara, ayar: alinan.append((tara, ayar)))
    monkeypatch.setattr(ovm, "tara", lambda s, kol=None, model=True: taranan.append(model))
    for argv, beklenen in ((["--modelsiz"], False), ([], True)):
        ovm.main(["--sinav", "s.toml", "--onbellek", *argv])
        tara, ayar = alinan.pop()
        assert ayar == sinav.Ayar(ayrinti=False, onbellek=True, model=beklenen)
        tara("q", False)
        assert taranan.pop() is False


@pytest.mark.parametrize(
    "durum",
    [(True, {}, 0), (False, {}, 1), (False, {"github-arama": "HTTP 502"}, 2),
     (False, {"repos/a/b": "HTTP 404"}, 1)],
)  # fmt: skip
def test_olc_cikis_kodu_gecer_kaldi_olculemedi(capsys, durum):
    """`--olc` (`sinav.altin`, gerçek altın set, sahte `tara`): çekirdek hepsi geçti 0, kaçan var
    1, kaçan yok ölçülemeyen var 2; aday zenginleştirmesinin ("/" anahtarlı) hatası ölçülemedi
    saymaz."""
    bulunan, taranamadi, kod = durum
    kabul = {s["metin"]: s["kabul"][0] for s in _dis.toml_oku(sinav.ALTIN)["sorgu"]}

    def tara(metin, model):
        adaylar = [temel.bos_aday(kabul[metin] if bulunan else "x/y", "")]
        return {"adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": taranamadi,
                "model": ""}  # fmt: skip

    with pytest.raises(SystemExit) as cikis:
        sinav.altin(tara, model=False)
    assert cikis.value.code == kod
    assert f"Karar: {('GEÇER', 'KALDI', 'ÖLÇÜLEMEDİ')[kod]}" in capsys.readouterr().out


def test_github_onbellegi_parametreye_gore_ayri_bayat_kayit_agdan(tmp_path, monkeypatch):
    """Aynı yol, farklı sorgu iki ayrı kayıt; `TAZELIK`'ten eski kayıt ağdan tazelenir, daha
    yenisi diskten gelir."""
    monkeypatch.setattr(_dis, "github", lambda yol, parametre=None, ham=False: f"{parametre}")
    with onbellek.acik(tmp_path / "gh") as sayac:
        assert onbellek.github("ara", {"q": 1}) != onbellek.github("ara", {"q": 2})
        assert sayac["ag"] == 2 and len(list((tmp_path / "gh").iterdir())) == 2
        kayit = next((tmp_path / "gh").iterdir())
        for yas, kaynak in ((onbellek.TAZELIK - 86400, "disk"), (onbellek.TAZELIK + 86400, "ag")):
            zaman = time.time() - yas
            os.utime(kayit, (zaman, zaman))
            once = sayac[kaynak]
            for q in (1, 2):  # biri eskitilen kayıt
                onbellek.github("ara", {"q": q})
            assert sayac[kaynak] > once, kaynak


def test_bag_olan_gecmis_okunmaz_varsayilan_yol_xdg_altinda(ortam, monkeypatch, capsys):
    sinav.kos(ortam / "s.toml", sahte_tara())
    (ortam / "gercek.jsonl").write_bytes((ortam / "gecmis.jsonl").read_bytes())
    (ortam / "gecmis.jsonl").unlink()
    (ortam / "gecmis.jsonl").symlink_to(ortam / "gercek.jsonl")
    capsys.readouterr()
    sinav.kos(ortam / "s.toml", sahte_tara())
    assert "önceki koşusu yok" in capsys.readouterr().out
    monkeypatch.delenv("LONCA_SINAV_GECMIS")
    monkeypatch.setenv("XDG_CACHE_HOME", str(ortam / "xdg"))
    assert sinav.gecmis_yolu() == ortam / "xdg" / "lonca" / "sinav" / "gecmis.jsonl"
