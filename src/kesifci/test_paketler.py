"""Paket yöneticisi önbelleği: günlük tazeleme, ağsızken bayat, 30 günden eskisi taranamadı."""

import os

import pytest

from omurga import kesif_paketler as kp
from omurga.ag import Taranamadi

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
    assert kp.onbellekli("brew", ag_yok, simdi + 3 * kp.GUN) == (KAYIT, "bayat: 3 gün")
    with pytest.raises(Taranamadi):
        kp.onbellekli("brew", ag_yok, simdi + 31 * kp.GUN)


def test_bozuk_onbellek_taranamadi(dizin):
    dizin.mkdir(parents=True)
    (dizin / "brew.json").write_text("{bozuk", encoding="utf-8")
    os.utime(dizin / "brew.json")
    with pytest.raises(Taranamadi):
        kp.onbellekli("brew", ag_yok)
