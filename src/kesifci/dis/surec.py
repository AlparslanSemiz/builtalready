"""Bağdaştırıcıların ortak altyapısı: süreç çağrısı (yalnız buradan; import-linter) ve repo kökü."""

import subprocess
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
Hata = subprocess.CalledProcessError  # çağıranlar subprocess içe almadan yakalar


def calistir(komut: list[str], zaman_asimi: float | None = None, girdi: str | None = None) -> str:
    """Komutu kabuksuz, liste argümanıyla koşar, stdout döndürür. `girdi` stdin'e yazılır (boş dize
    stdin'i kapatır; None ise stdin miras alınır).

    Hata varsa CalledProcessError ya da TimeoutExpired.
    """
    sonuc = subprocess.run(
        komut, check=True, capture_output=True, text=True, timeout=zaman_asimi, input=girdi
    )
    return sonuc.stdout
