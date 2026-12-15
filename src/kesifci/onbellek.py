"""GitHub cevaplarının isteğe bağlı disk önbelleği (`once-var-mi --sinav … --onbellek`): aynı sınavı
kotayı yakmadan yeniden koşmak için. Açıkken aynı (yol, parametre, ham) çağrısının cevabı
`TAZELIK` içinde diskten gelir; hata önbelleğe girmez. Kapalıyken (varsayılan) doğrudan
`omurga.ag.github`; davranış aynıdır. Cevap gövdesi ayrıştırılmadan saklanır (güvenilmeyen veri
olarak kalır, ayrıştırma yine çağıranda)."""

import contextlib
import hashlib
import json
import os
import stat
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from omurga.kesif import _dis

TAZELIK = 7 * 24 * 3600  # saniye: daha eski kayıt yok sayılır, ağdan tazelenir
DURUM: dict[str, Path | None] = {"dizin": None}
SAYAC = {"disk": 0, "ag": 0, "yazilamadi": 0}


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
        SAYAC["disk"] += 1
        return metin
    metin = _dis.github(yol, parametre, ham)
    SAYAC["ag"] += 1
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
        SAYAC["yazilamadi"] += 1
        if gecici is not None:
            gecici.unlink(missing_ok=True)
