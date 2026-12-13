"""Bağdaştırıcıların ortak altyapısı: süreç çağrısı (yalnız buradan; import-linter) ve repo kökü."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
Hata = subprocess.CalledProcessError  # çağıranlar subprocess içe almadan yakalar
ZamanAsimi = subprocess.TimeoutExpired
ORTAM_ADLARI = ("PATH", "HOME", "LANG", "USER")  # model CLI'ına geçen tek değişkenler (kimlik yok)


def calistir(komut: list[str], zaman_asimi: float | None = None, girdi: str | None = None) -> str:
    """Komutu kabuksuz, liste argümanıyla koşar, stdout döndürür. `girdi` stdin'e yazılır (boş dize
    stdin'i kapatır; None ise stdin miras alınır).

    Hata varsa CalledProcessError ya da TimeoutExpired.
    """
    sonuc = subprocess.run(
        komut, check=True, capture_output=True, text=True, timeout=zaman_asimi, input=girdi
    )
    return sonuc.stdout


@dataclass(frozen=True)
class Ortam:
    """Model CLI koşusunun ortamı: çalışma dizini, açıkça kurulan değişkenler (üst ortamdan miras
    yok), stdin (boşsa kapalı) ve süre kutusu."""

    dizin: Path
    degiskenler: dict[str, str]
    girdi: str = ""
    zaman_asimi: float = 600


def en_kucuk_ortam() -> dict[str, str]:
    """Yalnız `ORTAM_ADLARI`: token ve kimlik değişkeni geçmez (prototip tasarım kuralı 1)."""
    return {ad: os.environ[ad] for ad in ORTAM_ADLARI if ad in os.environ}


def kos(komut: list[str], ortam: Ortam) -> tuple[int, str, str]:
    """Komutu verilen ortamda kabuksuz koşar; çıkış kodu, stdout, stderr (hata yolunda da çıktı
    kaybolmaz). Süre aşılırsa TimeoutExpired."""
    sonuc = subprocess.run(
        komut,
        cwd=ortam.dizin,
        env=ortam.degiskenler,
        input=ortam.girdi,
        capture_output=True,
        text=True,
        timeout=ortam.zaman_asimi,
        check=False,
    )
    return sonuc.returncode, sonuc.stdout, sonuc.stderr
