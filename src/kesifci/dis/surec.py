"""Bağdaştırıcıların ortak altyapısı: süreç çağrısı (yalnız buradan; import-linter) ve repo kökü."""

import contextlib
import contextvars
import os
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]  # paket kökü (şema ve ayar dosyaları)
Hata = subprocess.CalledProcessError  # çağıranlar subprocess içe almadan yakalar
ZamanAsimi = subprocess.TimeoutExpired
ORTAM_ADLARI = ("PATH", "HOME", "LANG", "USER")  # model CLI'ına geçen tek değişkenler (kimlik yok)
SONLANMA_BEKLEMESI = 2.0  # saniye: SIGTERM'den sonra SIGKILL'e dek
CANLI: set[subprocess.Popen[str]] = set()  # koşan alt süreçler (kesintide grupları kapanır)
CANLI_KILIDI = threading.Lock()  # kayıt ve kapanış bayrağı (bloklayan başlatma kilit dışında)
KAPANIS = {"var": False}  # `cocuklari_oldur` açar: bundan sonra yeni süreç başlamaz
JETON: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "jeton", default=None
)
JETONLU: dict[subprocess.Popen[str], threading.Event] = {}  # vazgeçilebilir iş parçacığının süreci


class Kapaniyor(OSError):
    """Komut kapanıyor (Ctrl-C): yeni alt süreç başlatılmadı."""


def _grup_var(surec: subprocess.Popen[str]) -> bool:
    """Grupta yaşayan süreç var mı (lider biçilir: zombisi grubu canlı göstermesin)."""
    surec.poll()
    try:
        os.killpg(surec.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _gruplari_kapat(surecler: list[subprocess.Popen[str]]) -> None:
    """Süreçlerin bütün grupları (torunlar dahil: ör. node sarmalayıcısının başlattığı ikili)
    SIGTERM; grupların kapanması (yalnız liderin değil) en çok `SONLANMA_BEKLEMESI` beklenir, hâlâ
    yaşayan grup üyesi SIGKILL alır (SIGTERM'i yok sayan torun kalmasın); grup yoksa sessiz."""
    for surec in surecler:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(surec.pid, signal.SIGTERM)
    son = time.monotonic() + SONLANMA_BEKLEMESI
    while (kalan := [s for s in surecler if _grup_var(s)]) and time.monotonic() < son:
        time.sleep(0.02)
    for surec in kalan:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(surec.pid, signal.SIGKILL)


def cocuklari_oldur() -> None:
    """Koşan bütün alt süreç gruplarını kapatır (Ctrl-C: komut çıkmadan önce, öksüz kalmasın);
    bundan sonra yeni alt süreç başlamaz (`Kapaniyor`)."""
    with CANLI_KILIDI:
        KAPANIS["var"] = True
        canli = list(CANLI)
    _gruplari_kapat(canli)


@contextlib.contextmanager
def vazgecilebilir(jeton: threading.Event) -> Iterator[None]:
    """Blokta (bu iş parçacığında) başlayan süreçler `vazgec(jeton)` ile grubuyla kapanır; jeton
    kalkmışsa yeni süreç başlamaz (`Kapaniyor`). Eşzamanlı iki model çağrısının geç kalanı için."""
    bag = JETON.set(jeton)
    try:
        yield
    finally:
        JETON.reset(bag)


def vazgec(jeton: threading.Event) -> None:
    """Jetonun süreç gruplarını kapatır (torunlarıyla); bundan sonra o blokta süreç başlamaz."""
    with CANLI_KILIDI:
        jeton.set()
        hedef = [s for s, j in JETONLU.items() if j is jeton]
    _gruplari_kapat(hedef)


def _kaydet(surec: subprocess.Popen[str]) -> bool:
    """Süreci `CANLI`'ya (ve jetonu varsa `JETONLU`'ya) kaydeder; kapanış ya da jeton kalktıysa
    kaydetmez (False: geç doğan süreç kapatılır)."""
    with CANLI_KILIDI:
        if _durdu():
            return False
        CANLI.add(surec)
        if jeton := JETON.get():
            JETONLU[surec] = jeton
    return True


def _durdu() -> bool:
    """Kapanış ya da bu iş parçacığının jetonu kalktı mı (kilit altında çağrılır)."""
    return KAPANIS["var"] or bool((j := JETON.get()) and j.is_set())


@contextlib.contextmanager
def _sigint_ertele() -> Iterator[None]:
    """Ana iş parçacığında SIGINT'i blok bitene dek erteler, sonra yeniden yollar (başlatma ile
    kayıt arasında gelen Ctrl-C süreci öksüz bırakmasın). `pthread_sigmask` yetmez: Python
    işleyicisi sinyali hangi iş parçacığı alırsa alsın ana iş parçacığında koşar."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    gelen: list[int] = []
    eski = signal.signal(signal.SIGINT, lambda numara, _cerceve: gelen.append(numara))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, signal.SIG_DFL if eski is None else eski)
        if gelen:
            signal.raise_signal(signal.SIGINT)


def _baslat(komut: list[str], girdi: str | None, ortam: "Ortam | None") -> subprocess.Popen[str]:
    """Süreci başlatır ve `CANLI`'ya kaydeder. Bloklayabilen `Popen` kilit dışında (kapanış
    beklemesin); kayıt anında kapanış başlamışsa geç doğan süreç kapatılır (`Kapaniyor`)."""
    with CANLI_KILIDI:
        if _durdu():
            raise Kapaniyor("komut kapanıyor: yeni süreç başlatılmadı")
    with _sigint_ertele():
        surec = subprocess.Popen(
            komut,
            stdin=subprocess.PIPE if girdi is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            cwd=ortam.dizin if ortam else None,
            env=ortam.degiskenler if ortam else None,
        )
        gec = not _kaydet(surec)
    if gec:
        with surec:
            _gruplari_kapat([surec])
        raise Kapaniyor("komut kapanıyor: geç başlayan süreç kapatıldı")
    return surec


def _grupta_kos(
    komut: list[str], girdi: str | None, zaman_asimi: float | None, ortam: "Ortam | None" = None
) -> tuple[int, str, str]:
    """Kabuksuz, kendi süreç grubunda (yeni oturum) koşar: (kod, stdout, stderr). Süre dolunca ya
    da kesilince bütün grup kapanır, sonra TimeoutExpired (ya da kesinti) yeniden çıkar. Başlatma
    ve kayıt `_baslat`'ta; kapanış başladıysa süreç başlamaz ya da kapatılır (`Kapaniyor`)."""
    surec = _baslat(komut, girdi, ortam)
    with surec:
        try:
            cikti, hata = surec.communicate(girdi, timeout=zaman_asimi)
        except BaseException:
            _gruplari_kapat([surec])
            raise
        finally:
            with CANLI_KILIDI:
                CANLI.discard(surec)
                JETONLU.pop(surec, None)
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
