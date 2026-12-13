"""Dosya bağdaştırıcısı: repo kökünden göreli TOML ve JSON okuma."""

import json
import tomllib

from omurga.baglayicilar.surec import KOK


def toml_oku(yol):
    """Repo kökünden göreli TOML dosyasını okur."""
    with (KOK / yol).open("rb") as f:
        return tomllib.load(f)


def json_oku(yol):
    """Repo kökünden göreli JSON dosyasını (ör. omurga/sema/) okur."""
    return json.loads((KOK / yol).read_text(encoding="utf-8"))
