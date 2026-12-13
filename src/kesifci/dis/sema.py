"""JSON Schema bağdaştırıcısı (jsonschema): `omurga/sema/<ad>.json`'u okur, saf kurala verilecek
denetleyiciyi kurar. Kurallar dış kütüphane bilmez (alanlar/mimari-omurga.md §1)."""

import json
from collections.abc import Callable

from jsonschema import Draft202012Validator

from omurga.baglayicilar.surec import KOK


def denetleyici(ad: str) -> Callable[[dict], list[str]]:
    """Şemaya uymayan her alanı `yol: ileti` (kök `.`) diye veren işlev."""
    sema = json.loads((KOK / "omurga" / "sema" / f"{ad}.json").read_text(encoding="utf-8"))
    dogrulayici = Draft202012Validator(sema)

    def sorunlar(veri: dict) -> list[str]:
        hatalar = dogrulayici.iter_errors(veri)
        return sorted(f"{'/'.join(map(str, h.absolute_path)) or '.'}: {h.message}" for h in hatalar)

    return sorunlar
