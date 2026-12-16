"""Paket yöneticisi önbelleği: günlük tazeleme, ağsızken bayat, 30 günden eskisi taranamadı."""

import os

import pytest

from omurga.kesif import paketler as kp
from omurga.kesif._dis import Taranamadi
from omurga.kesif.kurallar import paket, temel

KAYIT = [["tmux", "Terminal multiplexer", "tmux/tmux", 5, "formula"]]


def ag_yok():
    raise Taranamadi("ağ yok")


@pytest.fixture(name="dizin")
def _dizin(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    return tmp_path / "lonca-kesifci"


def test_onbellek_tazeyse_indirmez_ag_yoksa_bayat_cok_eskiyse_taranamadi(dizin):
    with pytest.raises(Taranamadi):
        kp.onbellekli("brew", ag_yok)  # önbellek yok, ağ yok
    assert kp.onbellekli("brew", lambda: KAYIT) == (KAYIT, None)
    assert (dizin / "brew.json").exists()
    assert kp.onbellekli("brew", ag_yok) == (KAYIT, None)  # bir günden taze: indirilmez
    dosya = dizin / "brew.json"
    simdi = dosya.stat().st_mtime
    os.utime(dosya, (simdi - 3 * kp.GUN, simdi - 3 * kp.GUN))
    bayat = (KAYIT, "bayat: 3 gün (ağdan tazelenemedi)")
    assert kp.onbellekli("brew", ag_yok) == bayat
    os.utime(dosya, (simdi - 31 * kp.GUN, simdi - 31 * kp.GUN))
    with pytest.raises(Taranamadi):
        kp.onbellekli("brew", ag_yok)


def test_bozuk_onbellek_taranamadi(dizin):
    dizin.mkdir(parents=True)
    (dizin / "brew.json").write_text("{bozuk", encoding="utf-8")
    os.utime(dizin / "brew.json")
    with pytest.raises(Taranamadi):
        kp.onbellekli("brew", ag_yok)


def test_brew_dizini_acik_64_mb_sinirla_indirilir(monkeypatch):
    """formula.json ≈ 33 MB: varsayılan 2 MB sınırla Homebrew sessizce taranamadı olurdu."""
    sinirlar = []

    def getir(url, azami=None):
        sinirlar.append(azami)
        return '{"items": []}' if "analytics" in url else "[]"

    monkeypatch.setattr(kp, "getir", getir)
    assert kp.brew_indir() == []
    assert sinirlar == [64 * 1024 * 1024] * len(kp.BREW_DOSYALARI)


def test_taze_ama_bozuk_onbellek_bir_kez_yeniden_indirilir(dizin):
    dizin.mkdir(parents=True)
    (dizin / "brew.json").write_text("{bozuk", encoding="utf-8")
    assert kp.onbellekli("brew", lambda: KAYIT) == (KAYIT, None)
    assert kp.onbellekli("brew", ag_yok) == (KAYIT, None)  # yenisi yazıldı


def test_uzun_anlatim_github_aciklama_sinirinda():
    uzun = ["x", "a" * 5000, "o/r", 1, "formula"]
    assert len(paket.brew_adayi(uzun, 1)["metin"]) <= temel.ACIKLAMA_AZAMI + 2
