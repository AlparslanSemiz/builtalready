"""Anahtarsız ağ okuması: HTTPS GET ve GitHub REST (`gh` kuruluysa onunla). Her hata `Taranamadi`
olur; değer uydurulmaz. Kabuk açılmaz: `gh` yalnız `omurga/baglayicilar/github.py` üzerinden,
liste argümanıyla çağrılır."""

import dataclasses
import http.client
import json
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from omurga.baglayicilar.github import gh, kurulu

ZAMAN_ASIMI, GOVDE_AZAMI = 20, 2 * 1024 * 1024  # saniye; bayt (aşan cevap taranamadı)
# saniye: istek başına toplam süre (gövde dahil; büyük gövdede her MB sınırı için +1 sn). Soket
# zaman aşımı yalnız tek okuma içindir: bayt damlatan sunucu koşuyu böyle asılı tutamaz.
ISTEK_SURESI, PARCA = 30, 64 * 1024
ARAMA_ARALIGI = 2.1  # saniye: arama kotası okunamazsa çağrılar arası (30 çağrı/dk aşılmaz)
KOTA_BEKLEME = 30  # saniye: kota aşımında tek yeniden deneme öncesi (dakikalık pencere)
KOTA_TAVANI = 65  # saniye: kotanın sıfırlanmasını en çok bu kadar bekle (pencere 60 sn)
ESZAMAN_AZAMI = 8  # aynı anda en çok bu kadar istek (GitHub ikincil sınırı yığılmayı cezalandırır)
ESZAMAN = threading.BoundedSemaphore(ESZAMAN_AZAMI)
ISTEMCI = "tool-search/1"  # dış isteklerin User-Agent'ı: nötr (proje ya da kullanıcı adı taşımaz)
ARAMA_KILIDI = threading.Lock()


@dataclasses.dataclass
class Kota:
    """Arama kotası: sunucunun söylediği kalan hak (None: bilinmiyor), sıfırlanma anı (epoch) ve
    kota bilinmezken son aramanın anı (monotonic)."""

    kalan: int | None = None
    sifir: float = 0.0
    son: float = 0.0


ARAMA = Kota()


class Taranamadi(Exception):
    """Kaynağa ulaşılamadı ya da cevabı ayrıştırılamadı."""


class Uygulanamaz(Taranamadi):
    """Kaynak bu sorguyu kabul etmedi (HTTP 400 ya da 422: ör. npm metni 64 karakteri aşıyor).
    Kaynak bu sorgu için uygulanamaz sayılır; soru ölçülemez olmaz."""


REDDEDILDI = ("HTTP Error 400", "HTTP Error 422", "HTTP 400", "HTTP 422")

# JSON geçerli ama beklenen şemada değil
BICIM_HATASI = (KeyError, TypeError, AttributeError, ValueError)


def getir(url: str, basliklar: dict[str, str] | None = None, azami: int = GOVDE_AZAMI) -> str:
    """Anahtarsız HTTPS GET; gövdeyi metin döndürür. Her hata ve `azami` baytı aşan gövde
    `Taranamadi` (büyük dizin indirmesi sınırı açıkça büyütür, ör. Homebrew dizini)."""
    try:
        return getir_bayt(url, basliklar, azami).decode("utf-8")
    except UnicodeDecodeError as hata:
        raise Taranamadi("cevap UTF-8 değil") from hata


def getir_bayt(
    url: str, basliklar: dict[str, str] | None = None, azami: int = GOVDE_AZAMI
) -> bytes:
    """`getir`'in ham gövdeli biçimi (sıkıştırılmış arşiv); aynı sınırlar ve hata türleri."""
    if not url.startswith("https://"):
        raise Taranamadi("yalnız https")
    basliklar = {"User-Agent": ISTEMCI, **(basliklar or {})}
    istek = urllib.request.Request(url, headers=basliklar)  # noqa: S310  # yalnız https (üstte)
    son_tarih = time.monotonic() + ISTEK_SURESI + azami / (1 << 20)
    try:
        with ESZAMAN, urllib.request.urlopen(istek, timeout=ZAMAN_ASIMI) as cevap:  # noqa: S310  # yalnız https
            govde = _sureli_oku(cevap, azami, son_tarih)
    except (OSError, ValueError, http.client.HTTPException) as hata:  # IncompleteRead dahil
        tur = Uygulanamaz if str(hata).startswith(REDDEDILDI) else Taranamadi
        raise tur(str(hata)[:120] or type(hata).__name__) from hata
    if len(govde) > azami:
        raise Taranamadi(f"cevap {azami} baytı aşıyor")
    return govde


def _sureli_oku(cevap: Any, azami: int, son_tarih: float) -> bytes:  # HTTP cevabı (okunabilir)
    """Gövde parça parça, en çok `azami` + 1 bayt; `son_tarih` (monotonic) geçerse `Taranamadi`."""
    parcalar, boyut = [], 0
    while boyut <= azami and (parca := cevap.read(min(PARCA, azami + 1 - boyut))):
        parcalar.append(parca)
        boyut += len(parca)
        if time.monotonic() > son_tarih:
            raise Taranamadi("süre doldu (gövde okunurken)")
    return b"".join(parcalar)


def github(yol: str, parametre: dict[str, str | int] | None = None, ham: bool = False) -> str:
    """GitHub REST GET. `gh` varsa onunla (girişli, oran sınırı yüksek); yoksa anahtarsız. Arama
    çağrısı kotadan hak alır (`_arama_izni`: kota baştan önlenir, eşzamanlı çağrılar sırayla hak
    alır); kota yine aşılırsa (aynı kimliği başka süreç de kullanır) `KOTA_BEKLEME` bekleyip bir
    kez yeniden denenir."""
    try:
        return _github(yol, parametre or {}, ham)
    except Taranamadi as hata:
        if not yol.startswith("search/") or "rate limit" not in str(hata).lower():
            raise
    with ARAMA_KILIDI:
        ARAMA.sifir = 0.0  # sunucuyla çelişti: kota bir sonraki aramada yeniden okunur
    time.sleep(KOTA_BEKLEME)
    return _github(yol, parametre or {}, ham)


def _kotayi_oku() -> None:
    """Arama kotasını sunucudan okur (`rate_limit` kotaya sayılmaz); okunamazsa bir dakika
    boyunca bilinmiyor sayılır (çağrılar `ARAMA_ARALIGI` arayla)."""
    try:
        arama = json_oku(_github("rate_limit", {}, False))["resources"]["search"]
        ARAMA.kalan, ARAMA.sifir = int(arama["remaining"]), float(arama["reset"])
    except (Taranamadi, *BICIM_HATASI):
        ARAMA.kalan, ARAMA.sifir = None, time.time() + 60


def _arama_izni() -> None:
    """Arama kotasından bir hak alır: pencere yenilendiyse kota yeniden okunur; hak kalmadıysa
    sıfırlanma beklenir (en çok `KOTA_TAVANI`); kota bilinmiyorsa eski aralıkla beklenir."""
    with ARAMA_KILIDI:
        if time.time() >= ARAMA.sifir:
            _kotayi_oku()
        if ARAMA.kalan is not None and ARAMA.kalan <= 0:
            time.sleep(min(KOTA_TAVANI, max(0.0, ARAMA.sifir - time.time() + 1)))
            _kotayi_oku()
        if ARAMA.kalan is None:
            time.sleep(max(0.0, ARAMA.son + ARAMA_ARALIGI - time.monotonic()))
            ARAMA.son = time.monotonic()
        else:
            ARAMA.kalan -= 1


def _github(yol: str, parametre: dict[str, str | int], ham: bool) -> str:
    if yol.startswith("search/"):
        _arama_izni()
    kabul = "application/vnd.github.raw" if ham else "application/vnd.github+json"
    if kurulu():
        arg = ["api", "-X", "GET", yol, "-H", f"Accept: {kabul}"]
        for ad, deger in parametre.items():
            arg += ["-f", f"{ad}={deger}"]
        try:
            with ESZAMAN:
                return gh(*arg, zaman_asimi=ZAMAN_ASIMI)
        except (OSError, subprocess.SubprocessError) as hata:
            neden = f"{getattr(hata, 'stderr', '') or hata}"
            tur = Uygulanamaz if any(k in neden for k in REDDEDILDI) else Taranamadi
            raise tur(f"gh api {yol}: {neden}"[:160]) from hata
    sorgu = f"?{urllib.parse.urlencode(parametre)}" if parametre else ""
    return getir(f"https://api.github.com/{yol}{sorgu}", {"Accept": kabul})


def json_oku(metin: str, tur: type = dict) -> Any:  # JSON gövdesi: şekli çağıran doğrular
    """`tur` (nesne ya da liste) beklenen JSON cevabı; ayrıştırılamayan ya da başka türde cevap
    `Taranamadi`."""
    try:
        veri = json.loads(metin)
    except (ValueError, RecursionError) as hata:  # iç içe derin gövde de (tek kaynak düşer)
        raise Taranamadi("JSON ayrıştırılamadı") from hata
    if not isinstance(veri, tur):
        raise Taranamadi("cevap beklenen biçimde değil")
    return veri
