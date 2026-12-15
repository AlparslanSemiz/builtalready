"""Bağdaştırıcıların ortak altyapısı: süreç çağrısı (yalnız buradan; import-linter) ve repo kökü."""

import os
import signal
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
Hata = subprocess.CalledProcessError  # çağıranlar subprocess içe almadan yakalar
ZamanAsimi = subprocess.TimeoutExpired
ORTAM_ADLARI = ("PATH", "HOME", "LANG", "USER")  # model CLI'ına geçen tek değişkenler (kimlik yok)
SONLANMA_BEKLEMESI = 2.0  # saniye: SIGTERM'den sonra SIGKILL'e dek
CANLI: set[subprocess.Popen[str]] = set()  # koşan alt süreçler (kesintide grupları kapanır)
CANLI_KILIDI = threading.Lock()


def _grubu_kapat(surec: subprocess.Popen[str]) -> None:
    """Sürecin bütün grubu (torunlar dahil: ör. node sarmalayıcısının başlattığı ikili) SIGTERM,
    `SONLANMA_BEKLEMESI` sonra SIGKILL (SIGTERM'i yok sayan torun kalmasın); grup yoksa sessiz."""
    for isaret in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(surec.pid, isaret)
        except (ProcessLookupError, PermissionError):
            return
        try:
            surec.wait(SONLANMA_BEKLEMESI if isaret == signal.SIGTERM else None)
        except subprocess.TimeoutExpired:
            continue


def cocuklari_oldur() -> None:
    """Koşan bütün alt süreç gruplarını kapatır (Ctrl-C: komut çıkmadan önce, öksüz kalmasın)."""
    with CANLI_KILIDI:
        canli = list(CANLI)
    for surec in canli:
        _grubu_kapat(surec)


def _grupta_kos(
    komut: list[str], girdi: str | None, zaman_asimi: float | None, ortam: "Ortam | None" = None
) -> tuple[int, str, str]:
    """Kabuksuz, kendi süreç grubunda (yeni oturum) koşar: (kod, stdout, stderr). Süre dolunca ya
    da kesilince bütün grup kapanır, sonra TimeoutExpired (ya da kesinti) yeniden çıkar."""
    with subprocess.Popen(
        komut,
        stdin=subprocess.PIPE if girdi is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        cwd=ortam.dizin if ortam else None,
        env=ortam.degiskenler if ortam else None,
    ) as surec:
        with CANLI_KILIDI:
            CANLI.add(surec)
        try:
            cikti, hata = surec.communicate(girdi, timeout=zaman_asimi)
        except BaseException:
            _grubu_kapat(surec)
            raise
        finally:
            with CANLI_KILIDI:
                CANLI.discard(surec)
    return surec.returncode, cikti, hata


def calistir(komut: list[str], zaman_asimi: float | None = None, girdi: str | None = None) -> str:
    """Komutu kabuksuz, liste argümanıyla koşar, stdout döndürür. `girdi` stdin'e yazılır (boş dize
    stdin'i kapatır; None ise stdin miras alınır).

    Hata varsa CalledProcessError ya da TimeoutExpired. Süreç kendi grubunda koşar; süre dolunca
    torunlarıyla kapanır (`_grupta_kos`).
    """
    kod, cikti, hata = _grupta_kos(komut, girdi, zaman_asimi)
    if kod:
        raise subprocess.CalledProcessError(kod, komut, output=cikti, stderr=hata)
    return cikti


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
    kaybolmaz). Süre aşılırsa TimeoutExpired (süreç grubu torunlarıyla kapanmış)."""
    return _grupta_kos(komut, ortam.girdi, ortam.zaman_asimi, ortam)
