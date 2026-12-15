"""Paket yöneticisi kaynak ailesi (I-399; ağ ve yerel önbellek): Homebrew formül ve cask dizini
günde bir indirilir, depo dışında kullanıcı önbelleğinde sade kayıt olarak durur (≤ 30 gün);
arama yereldir (`omurga/kesif/kurallar/paket.py`). Ağ yoksa ve önbellek ≤ 30 günse önbellekten
"bayat" işaretiyle okunur; ikisi de yoksa `Taranamadi`. Okumalar `omurga.ag` üzerinden (yalnız
https, gövde sınırı açık); önbellek dosyası da güvenilmeyen veri sayılır (`json_oku`)."""

import contextlib
import functools
import json
import os
import pathlib
import threading
import time
from collections.abc import Callable

from omurga.kesif._dis import BICIM_HATASI, Taranamadi, getir, json_oku
from omurga.kesif.kurallar import paket

GUN = 86_400
TAZELEME, OMUR = GUN, 30 * GUN  # günde bir tazelenir; 30 günden eski önbellek kullanılmaz
DIZIN_AZAMI = 64 * 1024 * 1024  # formula.json ≈ 33 MB, cask.json ≈ 20 MB (15.12)
BREW_API = f"{paket.BREW}/api"
BREW_DOSYALARI = {
    "formula": "formula.json",
    "cask": "cask.json",
    "formula_kurulum": "analytics/install/30d.json",
    "cask_kurulum": "analytics/cask-install/30d.json",
}


def onbellek_dizini() -> pathlib.Path:
    """Kullanıcı önbellek dizini (depo dışı): `$XDG_CACHE_HOME` ya da `~/.cache`, altında
    `lonca-kesifci`."""
    kok = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(kok) / "lonca-kesifci"


def brew_indir() -> list[list]:
    """Homebrew dizinini ve 30 günlük kurulum analitiğini indirip sade kayıtlara çevirir."""
    veri = {
        ad: json_oku(getir(f"{BREW_API}/{yol}", azami=DIZIN_AZAMI), tur=dict if "_" in ad else list)
        for ad, yol in BREW_DOSYALARI.items()
    }
    kurulum = {"formula": veri["formula_kurulum"], "cask": veri["cask_kurulum"]}
    try:
        return paket.brew_kayitlari(veri["formula"], veri["cask"], kurulum)
    except BICIM_HATASI as hata:
        raise Taranamadi(f"Homebrew dizini biçim dışı ({type(hata).__name__})") from hata


def onbellekli(
    ad: str, indir: Callable[[], list], simdi: float | None = None
) -> tuple[list, str | None]:
    """`ad` önbellek dosyasının kayıtları ve bayatlık notu (taze ise None). Dosya bir günden
    eskiyse, yoksa ya da bozuksa `indir()` denenir; ağ hatasında ≤ `OMUR` önbellek "bayat" döner."""
    yol = onbellek_dizini() / f"{ad}.json"
    simdi = time.time() if simdi is None else simdi
    yas = simdi - yol.stat().st_mtime if yol.exists() else None
    if yas is not None and yas < TAZELEME:
        with contextlib.suppress(Taranamadi):  # taze ama bozuk: bir kez yeniden indirilir
            return json_oku(yol.read_text(encoding="utf-8"), tur=list), None
    try:
        kayitlar = indir()
    except Taranamadi:
        if yas is None or yas > OMUR:
            raise
        return json_oku(yol.read_text(encoding="utf-8"), tur=list), f"bayat: {int(yas // GUN)} gün"
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_suffix(".tmp")
    gecici.write_text(json.dumps(kayitlar, ensure_ascii=False), encoding="utf-8")
    gecici.replace(yol)
    return kayitlar, None


BREW_KILIDI = threading.Lock()  # eşzamanlı taramalar dizini bir kez okusun


@functools.cache
def _brew_dizini() -> tuple[list, str | None]:
    return onbellekli("brew", brew_indir)


def brew_dizini() -> tuple[list, str | None]:
    """Süreç içinde bir kez okunan Homebrew kayıtları ve bayatlık notu."""
    with BREW_KILIDI:
        return _brew_dizini()


def brew_ara(kumeler: list[set[str]]) -> tuple[list[dict], str | None]:
    """Homebrew'da yerel arama: (adaylar, bayatlık notu)."""
    kayitlar, bayat = brew_dizini()
    bulunan = paket.yerel_ara(kayitlar, kumeler)
    return [paket.brew_adayi(k, n) for n, (_, k) in enumerate(bulunan, 1)], bayat
