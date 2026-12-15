"""GitHub cevaplarının isteğe bağlı disk önbelleği (`once-var-mi --sinav … --onbellek`): aynı sınavı
kotayı yakmadan yeniden koşmak için. Açıkken aynı (yol, parametre, ham) çağrısının cevabı
`TAZELIK` içinde diskten gelir; hata önbelleğe girmez. Kapalıyken (varsayılan) doğrudan
`omurga.ag.github`; davranış aynıdır. Cevap gövdesi ayrıştırılmadan saklanır (güvenilmeyen veri
olarak kalır, ayrıştırma yine çağıranda). Ayrıca koşu içi bellek (`kosu`, `bir_kez`): bir tarama
boyunca aynı istek (alt sorgular aynı depoyu zenginleştirir) bir kez gider; eşzamanlı aynı istek
ilkini bekler, hata belleğe girmez."""

import contextlib
import hashlib
import json
import os
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path

from omurga.kesif import _dis

TAZELIK = 7 * 24 * 3600  # saniye: daha eski kayıt yok sayılır, ağdan tazelenir
DURUM: dict[str, Path | None] = {"dizin": None}
SAYAC = {"disk": 0, "ag": 0, "yazilamadi": 0}
KILIT = threading.Lock()  # sayaç ve koşu belleği eşzamanlı iş parçacıklarından yazılır
KOSU: dict[str, dict[str, Future[str]] | None] = {"bellek": None}


@contextlib.contextmanager
def kosu() -> Iterator[None]:
    """Blok boyunca koşu içi bellek açık (iç içe açılırsa dıştaki sürer)."""
    onceki = KOSU["bellek"]
    KOSU["bellek"] = {} if onceki is None else onceki
    try:
        yield
    finally:
        KOSU["bellek"] = onceki


def bir_kez(anahtar: str, getir: Callable[[], str]) -> str:
    """Koşu belleği açıksa aynı `anahtar` için `getir` bir kez çağrılır; eşzamanlı ikinci çağrı
    ilkinin sonucunu bekler. Hata belleğe girmez (sonraki çağrı yeniden dener)."""
    bellek = KOSU["bellek"]
    if bellek is None:
        return getir()
    with KILIT:
        gelecek, sahip = bellek.get(anahtar), False
        if gelecek is None:
            gelecek, sahip = bellek.setdefault(anahtar, Future()), True
    if not sahip:
        return gelecek.result()
    try:
        sonuc = getir()
    except BaseException as hata:
        with KILIT:
            bellek.pop(anahtar, None)
        gelecek.set_exception(hata)
        raise
    gelecek.set_result(sonuc)
    return sonuc


def _say(ad: str) -> None:
    with KILIT:
        SAYAC[ad] += 1


@contextlib.contextmanager
def acik(dizin: Path | None) -> Iterator[dict[str, int]]:
    """`dizin` verilirse blok boyunca önbellek açık; diskten, ağdan gelen ve diske yazılamayan
    çağrı sayısını verir."""
    DURUM["dizin"] = dizin
    SAYAC.update(disk=0, ag=0, yazilamadi=0)
    try:
        yield SAYAC
    finally:
        DURUM["dizin"] = None


def github(yol: str, parametre: dict[str, str | int] | None = None, ham: bool = False) -> str:
    """`omurga.ag.github` ile aynı imza; önbellek açıksa önce diske bakar."""
    dizin = DURUM["dizin"]
    if dizin is None:
        return _dis.github(yol, parametre, ham)
    anahtar = json.dumps([yol, parametre or {}, ham], sort_keys=True, ensure_ascii=False)
    dosya = dizin / f"{hashlib.sha256(anahtar.encode()).hexdigest()}.txt"
    if (metin := _oku(dosya)) is not None:
        _say("disk")
        return metin
    metin = _dis.github(yol, parametre, ham)
    _say("ag")
    _yaz(dosya, metin)
    return metin


def _oku(dosya: Path) -> str | None:
    """Taze, olağan dosya; sembolik bağ, başka tür dosya, okunamayan ya da eski kayıt ıskadır."""
    try:
        bilgi = dosya.lstat()
        if not stat.S_ISREG(bilgi.st_mode) or time.time() - bilgi.st_mtime >= TAZELIK:
            return None
        tanitici = os.open(dosya, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(tanitici, encoding="utf-8") as f:
            return f.read()
    except (OSError, ValueError):  # UnicodeDecodeError dahil
        return None


def _yaz(dosya: Path, metin: str) -> None:
    """Aynı dizinde geçici dosyadan yerine koyar (hedefteki bağ izlenmez); hata ölümcül değil."""
    gecici = None
    try:
        dosya.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tanitici, ad = tempfile.mkstemp(dir=dosya.parent, prefix=".yaz-", suffix=".tmp")
        gecici = Path(ad)
        with os.fdopen(tanitici, "w", encoding="utf-8") as f:
            f.write(metin)
        gecici.replace(dosya)
    except OSError:
        _say("yazilamadi")
        if gecici is not None:
            gecici.unlink(missing_ok=True)
