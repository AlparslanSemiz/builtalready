"""Paket yöneticisi kaynak ailesi (I-399; ağ ve yerel önbellek): Homebrew formül ve cask dizini
günde bir indirilir, depo dışında kullanıcı önbelleğinde sade kayıt olarak durur (≤ 30 gün;
okuma ve atomik yazma `onbellek.oku`/`yaz`);
arama yereldir (`src/kesifci/kurallar/paket.py`). Ağ yoksa ve önbellek ≤ 30 günse önbellekten
"bayat" işaretiyle okunur; ikisi de yoksa `Taranamadi`. Okumalar `kesifci.dis.ag` üzerinden (yalnız
https, gövde sınırı açık); önbellek dosyası da güvenilmeyen veri sayılır (`json_oku`)."""

import functools
import json
import os
import pathlib
import threading
from collections.abc import Callable

from kesifci import onbellek
from kesifci._dis import BICIM_HATASI, Taranamadi, getir, json_oku, kaynaklar
from kesifci.kurallar import paket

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
    """Kullanıcı önbellek dizini (depo dışı): `KESIF_ONBELLEK` ya da `$XDG_CACHE_HOME`/`~/.cache`
    altında `kesifci/onbellek` (eski yer `kesifci durum`da görünür, `yollar.py`)."""
    if yol := os.environ.get("KESIF_ONBELLEK"):
        return pathlib.Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(kok) / "kesifci/onbellek"


def brew_indir() -> list[list]:
    """Homebrew dizinini ve 30 günlük kurulum analitiğini indirip sade kayıtlara çevirir."""
    veri = {
        ad: json_oku(getir(f"{BREW_API}/{yol}", azami=DIZIN_AZAMI), tur=dict if "_" in ad else list)
        for ad, yol in BREW_DOSYALARI.items()
    }
    kurulum = {"formula": veri["formula_kurulum"], "cask": veri["cask_kurulum"]}
    try:
        return paket.brew_kayitlari(veri["formula"], veri["cask"], kurulum, kaynaklar.github_deposu)
    except BICIM_HATASI as hata:
        raise Taranamadi(f"Homebrew dizini biçim dışı ({type(hata).__name__})") from hata


def _liste_mi(metin: str) -> bool:
    try:
        return isinstance(json_oku(metin, tur=list), list)
    except Taranamadi:
        return False


def onbellekli(ad: str, indir: Callable[[], list]) -> tuple[list, str | None]:
    """`ad` önbellek kaydının kayıtları ve notu (taze ise None). Kayıt bir günden eskiyse, yoksa ya
    da bozuksa (silinir) `indir()` denenir; ağ hatasında ≤ `OMUR` kayıt "bayat" notuyla döner.
    Önbellek yazılamazsa indirilen kayıtlar yine döner, not düşer (`onbellek.yaz`)."""
    yol = onbellek_dizini() / f"{ad}.json"
    kayit = onbellek.oku(yol, OMUR, _liste_mi)
    if kayit is not None and kayit[1] < TAZELEME:
        return json_oku(kayit[0], tur=list), None
    try:
        kayitlar = indir()
    except Taranamadi:
        if kayit is None:
            raise
        bayat = f"bayat: {int(kayit[1] // GUN)} gün (ağdan tazelenemedi)"
        return json_oku(kayit[0], tur=list), bayat
    return kayitlar, onbellek.yaz(yol, json.dumps(kayitlar, ensure_ascii=False)) or None


BREW_KILIDI = threading.Lock()  # eşzamanlı taramalar dizini bir kez okusun


@functools.cache
def _brew_dizini() -> tuple[list, str | None]:
    return onbellekli("brew", brew_indir)


def brew_dizini() -> tuple[list, str | None]:
    """Süreç içinde bir kez okunan Homebrew kayıtları ve bayatlık notu."""
    with BREW_KILIDI:
        return _brew_dizini()


def brew_ara(kumeler: list[set[str]]) -> tuple[list[dict], str | None]:
    """Homebrew'da yerel arama: (adaylar, önbellek notu: bayat ya da yazılamadı)."""
    kayitlar, bayat = brew_dizini()
    bulunan = paket.yerel_ara(kayitlar, kumeler)
    return [paket.brew_adayi(k, n) for n, (_, k) in enumerate(bulunan, 1)], bayat
