"""Dosya bağdaştırıcısı: repo kökünden göreli TOML okuma."""

import tomllib

from omurga.baglayicilar.surec import KOK


def toml_oku(yol):
    """Repo kökünden göreli TOML dosyasını okur."""
    with (KOK / yol).open("rb") as f:
        return tomllib.load(f)
