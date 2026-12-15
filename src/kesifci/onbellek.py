"""GitHub cevaplarının isteğe bağlı disk önbelleği (`once-var-mi --sinav … --onbellek`): aynı sınavı
kotayı yakmadan yeniden koşmak için. Açıkken aynı (yol, parametre, ham) çağrısının cevabı
`TAZELIK` içinde diskten gelir; hata önbelleğe girmez. Kapalıyken (varsayılan) doğrudan
`omurga.ag.github`; davranış aynıdır. Cevap gövdesi ayrıştırılmadan saklanır (güvenilmeyen veri
olarak kalır, ayrıştırma yine çağıranda)."""

import contextlib
import hashlib
import json
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from omurga.kesif import _dis

TAZELIK = 7 * 24 * 3600  # saniye: daha eski kayıt yok sayılır, ağdan tazelenir
DURUM: dict[str, Path | None] = {"dizin": None}
SAYAC = {"disk": 0, "ag": 0}


@contextlib.contextmanager
def acik(dizin: Path | None) -> Iterator[dict[str, int]]:
    """`dizin` verilirse blok boyunca önbellek açık; diskten ve ağdan gelen çağrı sayısını verir."""
    DURUM["dizin"], SAYAC["disk"], SAYAC["ag"] = dizin, 0, 0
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
    with contextlib.suppress(OSError):
        if time.time() - dosya.stat().st_mtime < TAZELIK:
            SAYAC["disk"] += 1
            return dosya.read_text(encoding="utf-8")
    metin = _dis.github(yol, parametre, ham)
    SAYAC["ag"] += 1
    dizin.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=dizin, delete=False) as gecici:
        gecici.write(metin)
    Path(gecici.name).replace(dosya)
    return metin
