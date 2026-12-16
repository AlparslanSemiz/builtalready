"""Kalıcı sınav komutu (ağsız, sahte `tara` ve model önerisi): varsayılan çıktı ve geçmiş yalnız
sayı, karma ve soru numarası taşır; kısa sorgu iki kipte bir kez taranır; model açıkken iki taban
kolu da ölçülür; ölçülemeyen bir kez yeniden denenir, kalırsa paydadan çıkar ve çıkış kodu 2; fark
yalnız aynı sınavın aynı koşullardaki son koşusuyla; bozuk, bağ ya da yazılamaz geçmiş sonucu
engellemez; göreli yol çalışma dizinine göre."""

import hashlib
import json
import unicodedata

import pytest

from omurga.kesif import _dis, sinav
from omurga.kesif import katalog as kc
from omurga.kesif import model as km
from omurga.kesif import once_var_mi as ovm
from omurga.kesif.kurallar import temel

CUMLE = "I need a secret tool that does many different useful things for me"
SINAV = f"""
[[ihtiyac]]
kisa = "gizli kisa"
cumle = "{CUMLE}"
kabul = ["sahip/dogru"]
zorluk = "zor"
"""
GIZLI = ("gizli", "secret", "sahip/dogru", "model sorgu")
ONERI = {"queries": ["model sorgu"], "names": ["dogru"]}


def sahte_tara(bulunan=(), model="", cagrilar=None, kopuk=()):
    def tara(metin, acik):
        if cagrilar is not None:
            cagrilar.append((metin, acik))
        adaylar = [temel.bos_aday("x/y", "")]
        if metin in bulunan:
            adaylar.append(temel.bos_aday("sahip/dogru", ""))
        taranamadi = {"hn": "HTTP 502"} if metin in kopuk else {}
        return {"adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": taranamadi,
                "model": model if acik else ""}  # fmt: skip

    return tara


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    """Geçmiş geçici dizinde, commit sabit; model önerisi ve katalog çözümü sahte; sınav dosyası
    yazılmış."""
    monkeypatch.setenv("LONCA_SINAV_GECMIS", str(tmp_path / "gecmis.jsonl"))
    monkeypatch.setattr(sinav, "_commit", lambda: "abc1234")
    monkeypatch.setattr(
        km, "oneri", lambda metin, sor=None, taze=False: km.Cevap(ONERI, "", "codex", [])
    )
    monkeypatch.setattr(kc, "ad_coz", lambda adlar, kumeler: [
        temel.bos_aday(f"sahip/{a}", "") for a in adlar])  # fmt: skip
    (tmp_path / "s.toml").write_text(SINAV, encoding="utf-8")
    return tmp_path


def satir(cikti, kip):
    """Özet tablosunda kipin hücreleri (ilk eşleşen satır)."""
    bulunan = next(s for s in cikti.splitlines() if s.startswith(f"| {kip} |"))
    return [h.strip() for h in bulunan.strip("|").split("|")][1:]


def test_sinav_metin_basmaz_kisa_bir_kez_tabanlar_gecmis_ve_fark(ortam, capsys):
    cagrilar = []
    sinav.kos(ortam / "s.toml", sahte_tara({"gizli kisa"}, cagrilar=cagrilar))
    cikti = capsys.readouterr().out
    assert "önceki koşusu yok" in cikti and "Model yolu: açık" in cikti
    assert satir(cikti, "kisa-kapali") == ["1/1 [0.21-1.00]", "1/1 [0.21-1.00]", "0.50", "0"]
    assert satir(cikti, "cumle-acik")[:2] == ["0/1 [0.00-0.79]"] * 2
    assert satir(cikti, "cumle-ad")[2] == "1.00"  # ad tahmini 1. sırada (taban)
    assert "| 1 | zor |  | 2* | 2* | - | - | 1* | - |" in cikti and not any(
        g in cikti for g in GIZLI
    )
    assert cagrilar == [
        ("gizli kisa", False),
        (CUMLE, False),
        (CUMLE, ONERI),  # ürün kolu tabanlarla aynı öneriyi alır
        ("model sorgu", False),
    ]
    sinav.kos(ortam / "s.toml", sahte_tara({"gizli kisa", CUMLE}), sinav.Ayar(ayrinti=True))
    cikti = capsys.readouterr().out
    assert satir(cikti, "cumle-kapali")[0] == "1/1 [0.21-1.00] (+1)" and "gizli kisa" in cikti
    assert "| cumle-kapali | 0 / 1 (p=1.00) |" in cikti  # eşli: yalnız şimdi isabet
    gecmis = (ortam / "gecmis.jsonl").read_text(encoding="utf-8")
    assert len(gecmis.splitlines()) == 2 and not any(g in gecmis for g in GIZLI)
    kayit = json.loads(gecmis.splitlines()[0])
    assert kayit["model"] == {"acik": True, "kullanildi": 0, "dustu": 0, "dusen_sorular": []}
    assert (
        set(kayit["kosullar"]) == set(sinav.kural.KOSUL) - {"oneri_aile"}  # yalnız Codex: alan yok
        and kayit["kosullar"]["katalog"] == "yok"
        and kayit["kosullar"]["dizin"] == "kapalı"
    )
    assert kayit["isabet"]["cumle-ad"] == {"ilk10": [1], "ilk3": [1], "olculemedi": []}
    assert set(kayit["cagri"]) == {"https", "surec", "model"} and kayit["yeniden_denenen"] == 0
    assert kayit["model_cevabi"] == {"taze": 0, "onbellek": 1, "dustu": 0, "aile": {"codex": 1}}
    assert isinstance(kayit["sure_sn"], float)


def test_model_durumu_farkli_kosu_model_kollarini_karsilastirmaz(ortam, capsys, monkeypatch):
    """Model düşen soru model açık kollarda ölçülemez (C7); düşen soru kimlikleri kayıtta, farklıysa
    model açık kollar karşılaştırılmaz."""
    sinav.kos(ortam / "s.toml", sahte_tara(model="model yolu (codex): 2 sorgu"))

    def dusen(*_a, **_k):
        raise km.ModelYok("codex yok")

    monkeypatch.setattr(km, "oneri", dusen)
    with pytest.raises(SystemExit):  # model açık kollar ölçülemedi: çıkış 2
        sinav.kos(ortam / "s.toml", sahte_tara(model="model yolu (codex): 2 sorgu"))
    cikti = capsys.readouterr().out.split("Sınav ")[2]
    assert "AMA HİÇ KULLANILAMADI" in cikti and "model açık kollar karşılaştırılamaz" in cikti
    for kip in ("cumle-acik", "cumle-ad", "cumle-sorgu"):
        assert satir(cikti, kip)[0].startswith("0/(1−1)"), kip
    assert satir(cikti, "cumle-kapali")[0] == "0/1 [0.00-0.79] (=)"
    kayitlar = [json.loads(s) for s in (ortam / "gecmis.jsonl").read_text().splitlines()]
    assert [(k["model"]["dustu"], k["model"]["dusen_sorular"]) for k in kayitlar] == [
        (0, []), (1, [1])]  # fmt: skip


def test_fark_ayni_icerigin_ayni_kosuldaki_son_kosusuyla(ortam, capsys):
    """Başka sınavın kaydı karışmaz; yol değil içerik karması; ilk değil son kayıt; deney koşulu
    (`--kol`) farklı koşu karşılaştırılmaz."""
    (ortam / "b.toml").write_text(SINAV.replace("gizli kisa", "baska"), encoding="utf-8")
    (ortam / "kopya.toml").write_text(SINAV, encoding="utf-8")
    sinav.kos(ortam / "s.toml", sahte_tara())
    sinav.kos(ortam / "b.toml", sahte_tara({"baska"}))
    assert capsys.readouterr().out.count("önceki koşusu yok") == 2
    sinav.kos(ortam / "kopya.toml", sahte_tara({"gizli kisa"}))
    assert satir(capsys.readouterr().out, "kisa-kapali")[0].endswith("(+1)")
    sinav.kos(ortam / "s.toml", sahte_tara())
    assert satir(capsys.readouterr().out, "kisa-kapali")[0].endswith("(-1)")
    sinav.kos(ortam / "s.toml", sahte_tara({"gizli kisa"}), sinav.Ayar(kol="oyun"))
    cikti = capsys.readouterr().out
    assert "(kol): karşılaştırılamaz" in cikti and "Eşli" not in cikti
    assert satir(cikti, "kisa-kapali")[0] == "1/1 [0.21-1.00]"


def test_olculemeyen_bir_kez_yeniden_denenir_kalirsa_paydadan_cikar_kod_2(ortam, capsys):
    deneme = []

    def bir_kez_kopuk(metin, acik):
        deneme.append(metin)
        return sahte_tara(kopuk=() if deneme.count(metin) > 1 else (metin,))(metin, acik)

    sinav.kos(ortam / "s.toml", bir_kez_kopuk, sinav.Ayar(model=False))
    cikti = capsys.readouterr().out
    assert satir(cikti, "kisa-kapali")[3] == "0" and "yeniden denenen: 2" in cikti
    with pytest.raises(SystemExit) as cikis:
        sinav.kos(ortam / "s.toml", sahte_tara(kopuk=("gizli kisa",)), sinav.Ayar(model=False))
    cikti = capsys.readouterr()
    assert cikis.value.code == 2 and "1 ölçüm yeniden denemede de" in cikti.err
    assert satir(cikti.out, "kisa-kapali") == ["0/(1−1) [0.00-1.00] (karşılaştırılamaz)"] * 2 + [
        "0.00 (karşılaştırılamaz)", "1"]  # fmt: skip
    assert "| 1 | zor |  | ? | - |" in cikti.out


def test_yok_sorusu_paydaya_girmez_katman_dokumu(ortam, capsys):
    yok = '[[ihtiyac]]\nkisa = "bos alan"\nkabul = []\nbeklenen = "yok"\nkatman = "yok"\n'
    (ortam / "y.toml").write_text(SINAV + 'katman = "5k-ustu"\n' + yok, encoding="utf-8")
    sinav.kos(ortam / "y.toml", sahte_tara({"gizli kisa"}), sinav.Ayar(model=False))
    cikti = capsys.readouterr().out
    assert satir(cikti, "kisa-kapali")[0] == "1/1 [0.21-1.00]"  # yok sorusu paydada değil
    assert (
        "Yok soruları (1; isabet paydasına girmez), ilk 3'te gösterilen aday: kisa-kapali 1/3"
        in cikti
    )
    assert "| 5k-ustu | kisa-kapali | 1/1 [0.21-1.00] |" in cikti
    assert "| 2 |  | yok | yok:1 |" in cikti


def test_goreli_yol_calisma_dizinine_gore_bos_ve_bicim_disi_reddedilir(ortam, monkeypatch, capsys):
    monkeypatch.chdir(ortam)
    sinav.kos(sinav.Path("s.toml"), sahte_tara(), sinav.Ayar(model=False))
    assert "Sınav " in capsys.readouterr().out
    for icerik, ileti in (("sorgu = []\n", "soru yok"), (b"\xff", "biçim dışı")):
        yol = ortam / "bos.toml"
        yol.write_bytes(icerik if isinstance(icerik, bytes) else icerik.encode())
        with pytest.raises(SystemExit, match=ileti):
            sinav.kos(sinav.Path("bos.toml"), sahte_tara())
    with pytest.raises(SystemExit, match="okunamadı"):
        sinav.kos(sinav.Path("yok.toml"), sahte_tara())


def test_modelsiz_yalniz_kapali_kollar(ortam, capsys):
    cagrilar = []
    sinav.kos(ortam / "s.toml", sahte_tara(cagrilar=cagrilar), sinav.Ayar(model=False))
    cikti = capsys.readouterr().out
    assert {m for _, m in cagrilar} == {False} and "acik" not in cikti and "kapalı" in cikti
    assert "cumle-ad" not in cikti


@pytest.mark.parametrize(
    "gecmis", [b"\xff\xfe bozuk\n", b'{"sinav": "OZET", "sayilar": {"x": 1}}\n{bozuk\n']
)
def test_bozuk_gecmis_sonucu_engellemez(ortam, capsys, gecmis):
    ozet = hashlib.sha256(SINAV.encode()).hexdigest()[:16]
    (ortam / "gecmis.jsonl").write_bytes(gecmis.replace(b"OZET", ozet.encode()))
    sinav.kos(ortam / "s.toml", sahte_tara())
    assert satir(capsys.readouterr().out, "kisa-kapali")[0] == "0/1 [0.00-0.79]"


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
    assert satir(cikti, "kisa-kapali")[0] == "0/1 [0.00-0.79]" and "geçmişe yazılamadı" in cikti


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


def test_commit_kirli_eki(monkeypatch):
    def calistir(durum):
        return lambda komut, *_: "abc1234\n" if "rev-parse" in komut else durum

    monkeypatch.setattr(sinav, "calistir", calistir(" M omurga/x.py\n"))
    assert sinav._commit() == "abc1234-kirli"  # iç yardımcı doğrudan sınanır
    monkeypatch.setattr(sinav, "calistir", calistir(""))
    assert sinav._commit() == "abc1234"


def test_komut_katmani_bayraklari_ayara_ve_taraya_gecer(monkeypatch):
    """`once-var-mi --sinav <dosya> [--modelsiz] [--taze-model] [--kol]`: bayraklar `Ayar`'a, kipin
    model durumu `tara`ya gider (sahte `kos` ve `tara`)."""
    alinan, taranan = [], []
    monkeypatch.setattr(ovm.sinav, "kos", lambda yol, tara, ayar: alinan.append((tara, ayar)))
    monkeypatch.setattr(ovm, "tara", lambda s, kol=None, model=True: taranan.append((kol, model)))
    for argv, beklenen in (
        (["--modelsiz"], sinav.Ayar(onbellek=True, model=False)),
        (["--taze-model", "--kol", "oyun"], sinav.Ayar(onbellek=True, taze_model=True, kol="oyun")),
    ):
        ovm.main(["--sinav", "s.toml", "--onbellek", *argv])
        tara, ayar = alinan.pop()
        assert ayar == beklenen
        tara("q", False)
        assert taranan.pop() == (beklenen.kol, False)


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


def test_rapor_ve_ayrinti_sinav_dosyasindaki_kacis_dizisini_basmaz(ortam, capsys):
    """Sınav dosyasından gelen katman, zorluk ve metin (OSC 52, CSI, yön değiştirme) varsayılan
    raporda ve `--ayrinti`'da temizlenir (C14)."""
    kotu = SINAV.replace(
        'zorluk = "zor"', 'zorluk = "z\\u202e"\nkatman = "\\u001b]52;c;eA==\\u0007"'
    )
    (ortam / "k.toml").write_text(kotu.replace("gizli kisa", "gizli\\u009b kisa"), encoding="utf-8")
    sinav.kos(ortam / "k.toml", sahte_tara(), sinav.Ayar(ayrinti=True, model=False))
    cikti = capsys.readouterr().out
    assert (
        "]52;c;eA==" in cikti
        and "gizli kisa" in cikti
        and not any(unicodedata.category(k) in {"Cc", "Cf"} for k in cikti.replace("\n", ""))
    )
