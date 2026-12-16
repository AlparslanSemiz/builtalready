"""Model ailesi seçimi (ağsız, modelsiz; sahte sorucular): sınır iletisinin bitiş saati
ayrıştırılır, dolan aile süreçte ve diskte işaretlenip denenmez, bozuk işaret yok sayılır; öneri
Codex düşünce aynı istemle Claude'a gider, önbellek anahtarı aileyi taşır; web'in derin kipinde
iki aile aynı anda, geç kalanın süreç grubu kapanır; "Modeller" satırı ve sınav koşulu."""

import json
import threading
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from omurga.kesif import aile, web
from omurga.kesif import model as km
from omurga.kesif._dis import calistir, claude_cli, codex_cli
from omurga.kesif.kurallar import tablo as kt

YEREL = timezone(timedelta(hours=3))
SIMDI = datetime(2026, 12, 16, 15, 0, tzinfo=YEREL)
CUMLE = "I need a web server that sits in front of my apps and gets TLS certificates on its own"
ONERI = {"queries": ["reverse proxy"], "names": ["caddy"]}
SINIR = "You've hit your usage limit. Upgrade to Pro or try again at 4:17 PM."


@pytest.mark.parametrize(
    ("ileti", "beklenen"),
    [
        (SINIR, datetime(2026, 12, 16, 16, 17, tzinfo=YEREL)),
        ("usage limit, try again at 2:10 PM.", datetime(2026, 12, 17, 14, 10, tzinfo=YEREL)),
        ("You've hit your limit · resets 2:10pm", datetime(2026, 12, 17, 14, 10, tzinfo=YEREL)),
        ("hit your limit · resets 4pm (Europe/Istanbul)",
         datetime(2026, 12, 16, 13, 0, tzinfo=UTC)),
        ("try again at Dec 17th, 2026 4:17 PM.", datetime(2026, 12, 17, 16, 17, tzinfo=YEREL)),
        ("try again in 2 hours 5 minutes", SIMDI + timedelta(hours=2, minutes=5)),
        ("limit reached|1797440400", datetime.fromtimestamp(1797440400, UTC)),
        ("usage limit; resets 2", None),  # saatsiz sayı
        ("usage limit; try again at 13:75", None),
        ("usage limit; try again at Jan 1st, 2020 1:00 PM", None),  # geçmiş
        ("usage limit reached", None),
    ],
)  # fmt: skip
def test_bitis_saati_ayristirilir_ayristirilamazsa_none(ileti, beklenen):
    assert aile.bitis_coz(ileti, SIMDI) == beklenen


def test_sinirda_aile_dolu_isaretlenir_denenmez_diskten_okunur_bozugu_yok_sayilir():
    assert aile.neden("codex", "codex 1: auth failed TOKEN=x") == "codex 1"  # sınır değil
    assert aile.dolu_notu("codex") is None
    notu = aile.neden("codex", "codex 1: You've hit your usage limit.")  # saat yok: 15 dk
    assert notu.startswith("sınır dolu (bitiş ") and aile.dolu_notu("codex") == notu
    assert 14 * 60 < aile.DOLU["codex"] - time.time() <= 15 * 60
    cagrilan = []
    sonuc = aile.dene(("codex", "claude"), lambda a: cagrilan.append(a) or a, km.ModelYok)
    assert cagrilan == ["claude"] and sonuc == ("claude", "claude", [f"codex: {notu}"])
    aile.DOLU.clear()  # yeni süreç: işaret diskten
    assert aile.dolu_notu("codex") == notu
    yol = aile.kp.onbellek_dizini() / "aile" / "codex.json"
    for bozuk in ("{bozuk", '{"bitis": "yarın"}'):
        yol.write_text(bozuk)
        aile.DOLU.clear()
        assert aile.dolu_notu("codex") is None and not yol.exists()  # bozuk: silinir
    yol.write_text(json.dumps({"bitis": time.time() - 5}))  # süresi geçmiş
    assert aile.dolu_notu("codex") is None
    kota = {"yuzde": 100.0, "sifirlanma": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    aile.neden("claude", "claude 1: success", kota)  # Claude'un kota olayı da sınırdır
    assert 3500 < aile.DOLU["claude"] - time.time() <= 3600


def test_akis_iletisi_sinir_metnini_tasir():
    olay = {"type": "turn.failed", "error": {"message": SINIR}}
    assert codex_cli.akis_hatasi(f"bozuk\n{json.dumps(olay)}\n") == SINIR
    sonuc = {"type": "result", "is_error": True, "subtype": "success", "result": "resets 2:10pm"}
    assert claude_cli.akis_coz(json.dumps(sonuc), aile.kp.onbellek_dizini())["hata"] == (
        "success: resets 2:10pm"
    )


@pytest.fixture
def sorucular(modelli, monkeypatch):
    """Codex sınırda düşer (gerçek ileti biçimi), Claude cevap verir; sorulan istemler."""
    sorulan = []

    def codex(istem, sema_adi, sure):
        sorulan.append(("codex", istem))
        raise km.ModelYok(aile.neden("codex", f"codex 1: {SINIR}"))

    def claude(istem, sema_adi, model, sure):
        sorulan.append(("claude", istem))
        return ONERI

    monkeypatch.setattr(km.mc, "codex_sor", codex)
    monkeypatch.setattr(km.mc, "claude_sor", claude)
    return sorulan


def test_oneri_codex_duserse_ayni_istem_claudea_onbellek_aileli(sorucular):
    cevap = km.oneri(CUMLE)
    assert cevap.veri == ONERI and cevap.aile == "claude"
    assert [a for a, _ in sorucular] == ["codex", "claude"]
    assert sorucular[0][1] == sorucular[1][1] == km.ISTEM + CUMLE
    assert cevap.dusen[0].startswith("codex: sınır dolu (bitiş ")
    aile.DOLU.clear()
    (aile.kp.onbellek_dizini() / "aile" / "codex.json").unlink()
    assert km.oneri(CUMLE).aile == "claude" and len(sorucular) == 2  # taze cevap: kimse sorulmaz
    claude_yolu = km.mc._yol(km.mc.aile_sorusu(km.mc.Soru(f"1\n{CUMLE}", "", ""), "claude"))
    codex_yolu = km.mc._yol(km.mc.Soru(f"{km.SURUM}\n{CUMLE}", "", ""))
    assert claude_yolu.exists() and not codex_yolu.exists()
    codex_yolu.write_text(json.dumps(ONERI | {"names": ["eski"]}))  # eski biçim Codex kaydı
    assert km.oneri(CUMLE)[:3] == (ONERI | {"names": ["eski"]}, "", "codex")


def test_genislet_modeller_ve_tablo_satiri(sorucular):
    s = {"aranan": CUMLE, "adaylar": [], "bakilan_kaynaklar": [], "taranamadi": {},
         "uygulanamaz": {}, "kayitta": []}  # fmt: skip
    km.genislet(CUMLE, lambda q: s if q == CUMLE else s | {"adaylar": []})
    assert "model yolu (claude)" in s["model"] and s["modeller"]["oneri"] == "claude"
    assert kt.modeller(s) == s["modeller"]  # düşen var: görünür
    aile.kaydet(s, "web", "claude+codex", ["codex: 90 sn'de yetişmedi, bırakıldı"])
    aile.kaydet(s, "hakem", "claude")
    satir = kt.modeller_satiri(s["modeller"])
    assert satir.startswith("Modeller: öneri claude · web claude+codex · hakem claude · düşen: ")
    assert "web (codex: 90 sn" in satir and kt.json_izdusumu(s)["modeller"] == s["modeller"]
    yalniz = {"adaylar": [], "modeller": {"oneri": "codex"}}  # anahtarlar kapalı: eskisi gibi
    assert kt.modeller(yalniz) is None and "modeller" not in kt.json_izdusumu(yalniz)


def test_esli_iki_aile_ayni_anda_gec_kalanin_sureci_kapanir(monkeypatch):
    monkeypatch.setattr(aile, "GEC_KALMA", 0.3)
    bitti = threading.Event()

    def cagir(a):
        if a == "codex":
            return "hızlı"
        try:
            calistir(["sleep", "30"], 60)  # geç kalan: gerçek süreç grubu
        finally:
            bitti.set()
        return "geç"

    bas = time.monotonic()
    hazir, dusen = aile.esli(("codex", "claude"), cagir, web.WebYok)
    assert hazir == {"codex": "hızlı"} and time.monotonic() - bas < 5
    assert dusen == ["claude: 0.3 sn'de yetişmedi, bırakıldı"]
    assert bitti.wait(3)  # süreç grubu kapandı: iş parçacığı 30 sn beklemeden bitti


def test_esli_biri_duserse_oteki_yeter_ikisi_de_beklenir(monkeypatch):
    def cagir(a):
        if a == "codex":
            raise web.WebYok("codex 1")
        time.sleep(0.1)
        return "geç ama tek"

    assert aile.esli(("codex", "claude"), cagir, web.WebYok) == (
        {"claude": "geç ama tek"}, ["codex: codex 1"])  # fmt: skip


def test_gercek_yol_codex_sinirda_claude_cevaplar_codex_bir_daha_denenmez(modelli, monkeypatch):
    """CLI sahteleri: Codex'in `--json` akışında sınır iletisi, Claude'un yapılı çıktısı."""
    codex, claude = [], []
    olay = json.dumps({"type": "turn.failed", "error": {"message": SINIR}})
    monkeypatch.setattr(codex_cli, "kos", lambda k, o: codex.append(o.girdi) or (1, olay, ""))
    sonuc = json.dumps({"type": "result", "structured_output": ONERI, "num_turns": 1})
    monkeypatch.setattr(claude_cli, "kos", lambda k, o: claude.append(k) or (0, sonuc, ""))
    cevap = km.oneri(CUMLE)
    assert (cevap.veri, cevap.aile) == (ONERI, "claude") and len(codex) == 1
    assert "sınır dolu (bitiş " in cevap.dusen[0] and SINIR not in cevap.dusen[0]
    komut = claude[0]
    assert komut[komut.index("--tools") + 1] == "" and komut[komut.index("--model") + 1] == "sonnet"
    assert km.oneri(CUMLE + " too").aile == "claude" and len(codex) == 1  # dolu: denenmez
    aile.DOLU.clear()
    with pytest.raises(web.WebYok, match="sınır dolu"):  # web'in Codex yolu da işaretler
        web._codex("ihtiyaç", 5)


@pytest.mark.parametrize(
    ("ileti", "cagri"), [("göz araç çağırdı", 3), ("claude 1", 2), ("süre kutusu doldu", 2)]
)
def test_hepsi_dusunce_yalniz_gecici_hatada_son_aileye_bir_hak_daha(ileti, cagri):
    """Gerçek koşu (16.12): Codex dolu, Claude bir kez araç çağırmaya kalktı; hakem hükümsüz
    kaldı. Kalıcı hata (giriş, süre) yinelenmez."""
    cagrilan = []

    def cagir(a):
        cagrilan.append(a)
        if len(cagrilan) < 3:
            raise km.ModelYok(ileti)
        return "cevap"

    if cagri == 3:
        assert aile.dene(("codex", "claude"), cagir, km.ModelYok)[:2] == ("cevap", "claude")
    else:
        with pytest.raises(km.ModelYok):
            aile.dene(("codex", "claude"), cagir, km.ModelYok)
    assert len(cagrilan) == cagri
