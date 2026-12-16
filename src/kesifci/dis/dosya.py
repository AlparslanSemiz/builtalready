"""Dosya bağdaştırıcısı: repo kökünden göreli TOML okuma ve koşu kaydı deposu (alanlar/omurga-mvp.md
§2 madde 11; `KayitDeposu` + `KotaOlcer`). Kayıtlar işçinin yalıtımına bağlanmayan dizindedir
(`ocak`'ta `/var/lib/lonca/kosu/`, Mac'te `~/.local/state/lonca/kosu/`); her kayıt yazılmadan önce
bütün dizgeleriyle maskeden geçer."""

import tomllib
from pathlib import Path

from kesifci.dis.surec import KOK


def toml_oku(yol: str | Path) -> dict:
    """Repo kökünden göreli TOML dosyasını okur."""
    with (KOK / yol).open("rb") as f:
        return tomllib.load(f)


def toml_coz(bayt: bytes) -> dict:
    """Bir kez okunmuş dosya baytlarından TOML (karma ve içerik aynı bayttan); UTF-8 ve TOML hatası
    `ValueError`."""
    return tomllib.loads(bayt.decode("utf-8"))
