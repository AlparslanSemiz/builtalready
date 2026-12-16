"""Küçük araç puanı: güncellik donma tarihine göre ve yumuşak (1 yıla dek ceza yok, 3 yılda
yarı, tarih yoksa ceza yok); kalite yalnız dosyadaki alanlardan; arşivli ya da 3+ yıl itilmemiş
aday ağırlıklar sıfırken de geride; yıldız yalnız eşitlik bozar."""

from datetime import date

from omurga.kesif.kurallar import kucuk_puan as kp

DONMA = date(2026, 10, 22)


def _aday(ad, itme="2026-09-01", **ek):
    """Aday satırı; `ek`: yildiz, arsiv, lisans, konular, aciklama."""
    aciklama = ek.get("aciklama", "split pdf pages fast")
    katalog = {"son_itme": itme, "yildiz": ek.get("yildiz", 60), "arsiv": ek.get("arsiv", False),
               "lisans": ek.get("lisans", "MIT")}  # fmt: skip
    konular = list(ek.get("konular", ("pdf",)))
    return {"ad": ad, "metin": f"{ad} {aciklama}", "aciklama": aciklama, "konular": konular,
            "katalog": katalog}  # fmt: skip


def test_guncellik_donma_tarihine_gore_yumusak():
    assert kp.guncellik(_aday("a", "2025-11-01"), DONMA) == 1.0  # bugüne göre 1 yıldan eski
    assert round(kp.guncellik(_aday("a", "2024-10-22"), DONMA), 2) == 0.75
    assert kp.guncellik(_aday("a", "2019-01-01"), DONMA) == kp.ESKI  # elenmez, geride
    assert kp.guncellik(_aday("a", "?"), DONMA) == 1.0  # tarih yok: ceza uydurulmaz


def test_kalite_yalniz_dosyadaki_alanlardan():
    assert kp.kalite(_aday("a")) == 1.0
    eksik = _aday("a", lisans="yok", konular=(), aciklama="x", arsiv=True)
    assert kp.kalite(eksik) == 0.0
    assert kp.kalite(_aday("a", lisans="yok")) == 0.75


def test_arsivli_ve_eski_agirliklar_sifirken_de_geride(monkeypatch):
    monkeypatch.setattr(kp, "AGIRLIK", {"sira": 0.5, "kalite": 0.0, "guncellik": 0.0})
    kumeler = [{"pdf"}]
    adaylar = [_aday("eski", "2020-01-01"), _aday("arsiv", arsiv=True), _aday("iyi")]
    assert [a["ad"] for a in kp.sirala(adaylar, kumeler, DONMA)] == ["iyi", "eski", "arsiv"]


def test_yildiz_yalniz_esitlik_bozar_kalite_ve_guncellik_one_alir(monkeypatch):
    kumeler = [{"pdf"}]
    bayat = _aday("bayat", "2022-06-01", yildiz=9000, lisans="yok", konular=())
    taze = _aday("taze", yildiz=10)
    assert [a["ad"] for a in kp.sirala([bayat, taze], kumeler, DONMA)] == ["taze", "bayat"]
    esit = [_aday("az", yildiz=10), _aday("cok", yildiz=500)]
    monkeypatch.setitem(kp.AGIRLIK, "sira", 0.0)  # sıra payı yokken puanlar eşit
    assert kp.sirala(esit, kumeler, DONMA)[0]["ad"] == "cok"
    puanlar = [kp.puan(a, 1, kumeler, DONMA) for a in esit]
    assert puanlar[0] == puanlar[1]  # yıldız puana girmez
