"""Sınavın koşul, hüküm ve kâhin kolu (T5, T6; uydurma sınav dosyası, sahte `tara`, ağsız):
ihlal ve yakın depo ilk 3'te sayılır, hüküm dağılımı aracı olan / yok / not=belirsiz ayrı,
kâhin kolu yalnız `amac` taşıyan soruda ve amaç şemayla denetlenip çağıranın amacı yolundan."""

import pytest

from omurga.kesif import model as km
from omurga.kesif import sinav
from omurga.kesif.kurallar import sinav as kural
from omurga.kesif.kurallar import temel

C1 = "I need a markdown linter that never needs any Node.js runtime at all"
C2 = "I need a tool that turns my thoughts into finished tax forms automatically"
C3 = "I need some helper that does several vague things around my documents"
SINAV = f"""
[[ihtiyac]]
cumle = "{C1}"
kabul = ["o/dogru"]
ihlal = ["o/kotu: Node.js ister"]
tip = "olumsuz"
amac = {{ is = "Lint markdown files.", must_not = ["Node.js"], bicim = "cli" }}

[[ihtiyac]]
cumle = "{C2}"
kabul = []
beklenen = "yok"
yakin = ["o/yakin: vergi formu doldurmaz"]

[[ihtiyac]]
cumle = "{C3}"
kabul = ["o/dogru"]
not = "belirsiz"
"""
HUKUM = {C1: "guclu-aday-yok", C2: "parca", C3: None}  # C3: hakem düştü


def sahte_tara(cagrilar):
    def tara(metin, model):
        cagrilar.append((metin, model))
        kahin = isinstance(model, km.Hazir)
        adlar = {C1: ["o/kotu", "o/dogru"], C2: ["o/yakin"], C3: ["o/dogru"]}[metin]
        adlar = ["o/dogru"] if kahin else adlar
        hukum = "kullan" if kahin else HUKUM[metin]
        etiket = {"o/DOGRU": "uygun" if kahin else "bilinmiyor"}
        sonuc = {"adaylar": [temel.bos_aday(a, "") for a in adlar], "bakilan_kaynaklar": ["hn"],
                 "taranamadi": {}, "model": ""}  # fmt: skip
        return sonuc | ({"hakem": {"hukum": hukum, "etiketler": etiket}} if model else {})

    return tara


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    monkeypatch.setenv("LONCA_SINAV_GECMIS", str(tmp_path / "gecmis.jsonl"))
    monkeypatch.setattr(sinav, "_commit", lambda: "abc1234")
    oneri = {"queries": [], "names": []}
    monkeypatch.setattr(
        km, "oneri", lambda metin, sor=None, taze=False: km.Cevap(oneri, "", "codex", [])
    )
    (tmp_path / "s.toml").write_text(SINAV, encoding="utf-8")
    return tmp_path


def _satir(cikti, kip):
    tablo = cikti.split("Koşul ve hüküm:", 1)[1]
    return next(s for s in tablo.splitlines() if s.startswith(f"| {kip} |")).split(" | ")[1:]


def test_ihlal_yakin_hukum_dagilimi_ve_kahin_kolu(ortam, capsys):
    cagrilar = []
    sinav.kos(ortam / "s.toml", sahte_tara(cagrilar))
    cikti = capsys.readouterr().out
    acik = _satir(cikti, "cumle-acik")
    assert acik == ["1/1", "1/1", "0 / 0 / 1 / 0 / 1", "bilinmiyor 1", "0 / 0 / 0 / 1", "0 / 1",
                    "1", "- |"]  # fmt: skip  # parça ayrı sütun (aracı olan / yok)
    baslik, ayrac, satir = cikti.split("Koşul ve hüküm:\n\n", 1)[1].splitlines()[:3]
    assert baslik.count("|") == ayrac.count("|") == satir.count("|") == 10  # 9 sütun
    kahin = _satir(cikti, "cumle-kahin")
    assert kahin[:4] == ["0/1", "0/0", "1 / 0 / 0 / 0 / 1", "uygun 1"]  # yalnız amaçlı soru
    assert _satir(cikti, "cumle-kapali")[2:7] == ["0 / 0 / 0 / 0 / 0", "-", "0 / 0 / 0 / 0",
                                                  "0 / 0", "0"]  # fmt: skip
    hazir = [m for _, m in cagrilar if isinstance(m, km.Hazir)]
    girdi = hazir[0].girdi or {}
    assert len(hazir) == 1 and girdi["is"] == "Lint markdown files." and not hazir[0].kapali
    assert girdi["must_not"] == [{"metin": "Node.js", "kaynak": "girdi"}]
    for gizli in ("o/kotu", "Node.js ister", "o/yakin", "vergi"):
        assert gizli not in cikti  # metin ve ad basılmaz


def test_amacsiz_sinavda_kahin_yok_kosul_tablosu_yok(ortam, capsys):
    (ortam / "d.toml").write_text(f'[[ihtiyac]]\ncumle = "{C3}"\nkabul = ["o/dogru"]\n')
    bos = {"adaylar": [], "bakilan_kaynaklar": ["hn"], "taranamadi": {}, "model": ""}
    sinav.kos(ortam / "d.toml", lambda _m, _a: bos)
    cikti = capsys.readouterr().out
    assert "cumle-kahin" not in cikti and "Koşul ve hüküm" not in cikti
    assert kural.kipler(True) == kural.kipler(True, False)
    assert kural.KAHIN not in kural.kipler(True) and kural.KAHIN not in kural.kipler(False, True)


@pytest.mark.parametrize(
    "ek",
    [
        'ihlal = ["o/kotu"]',
        'yakin = "o/x: y"',
        'not = "belki"',
    ],
)
def test_bicim_disi_alan_reddedilir(ortam, ek):
    (ortam / "b.toml").write_text(f'[[ihtiyac]]\ncumle = "{C3}"\nkabul = ["o/a"]\n{ek}\n')
    with pytest.raises(SystemExit, match="biçim dışı"):
        sinav.kos(ortam / "b.toml", sahte_tara([]))


@pytest.mark.parametrize(
    "amac", ['{ bilinmeyen = "x" }', "{ must = [3] }", '"tablo değil"',
             "{ must = [" + ", ".join(f'"k{i}"' for i in range(9)) + "] }"],
)  # fmt: skip
def test_bozuk_amacli_soru_kahinde_olculemedi_sinav_dusmez(ortam, capsys, amac):
    """Tek bozuk `amac` bütün sınavı düşürmez: o soru kâhin kolunda ölçülemedi (çıkış 2)."""
    bloklar = SINAV.split("[[ihtiyac]]")  # C1'in amacı bozulur, C3'e sağlam amaç
    c1 = "\n".join(s for s in bloklar[1].splitlines() if not s.startswith("amac"))
    dosya = "[[ihtiyac]]".join([bloklar[0], c1 + f"\namac = {amac}\n", bloklar[2],
                                bloklar[3] + 'amac = { is = "x" }\n'])  # fmt: skip
    (ortam / "k.toml").write_text(dosya, encoding="utf-8")
    cagrilar = []
    with pytest.raises(SystemExit) as cikis:
        sinav.kos(ortam / "k.toml", sahte_tara(cagrilar))
    assert cikis.value.code == 2
    cikti = capsys.readouterr()
    assert "| cumle-kahin |" in cikti.out and "1 ölçüm yeniden denemede" in cikti.err
    assert len([m for _, m in cagrilar if isinstance(m, km.Hazir)]) == 1  # sağlam soru ölçüldü


def test_altin_bicimi_ek_alanlari_tasir():
    s = kural.sorular({"sorgu": [
        {"tur": "kisa", "metin": "md lint", "kabul": ["o/a"], "ihlal": ["O/K: neden"]},
        {"tur": "cumle", "metin": C1, "kabul": ["o/a"], "not": "belirsiz"}]})  # fmt: skip
    assert len(s) == 1 and s[0]["ihlal"] == ["o/k"] and s[0]["belirsiz"]


def test_web_kolu_yalniz_anahtarla_ayni_oneriyle_web_ister(ortam, capsys, monkeypatch):
    cagrilar = []
    sinav.kos(ortam / "s.toml", sahte_tara(cagrilar))
    assert "cumle-web" not in capsys.readouterr().out  # kapalı: kol listesi aynı
    assert kural.kipler(True, True) == kural.kipler(True, True, False)
    monkeypatch.setenv("LONCA_SINAV_WEB", "1")
    cagrilar.clear()
    sinav.kos(ortam / "s.toml", sahte_tara(cagrilar))
    assert "| cumle-web |" in capsys.readouterr().out
    webli = [m for _, m in cagrilar if isinstance(m, km.Hazir) and m.web]
    assert len(webli) == 3 and {m.web for m in webli} == {"oto"}
    assert all(m.oneri == {"queries": [], "names": []} and not m.kapali for m in webli)
