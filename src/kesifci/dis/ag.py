"""Anahtarsız ağ okuması: HTTPS GET ve GitHub REST (`gh` kuruluysa onunla). Her hata `Taranamadi`
olur; değer uydurulmaz. Kabuk açılmaz: `gh` yalnız `omurga/baglayicilar/github.py` üzerinden,
liste argümanıyla çağrılır."""

import http.client
import json
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Any

from omurga.baglayicilar.github import gh, kurulu

ZAMAN_ASIMI, GOVDE_AZAMI = 20, 2 * 1024 * 1024  # saniye; bayt (aşan cevap taranamadı)
ARAMA_ARALIGI, ARAMA = 2.1, {"son": 0.0}  # GitHub arama API'si: 30 çağrı/dk; aşılmadan beklenir
KOTA_BEKLEME = 30  # saniye: kota aşımında tek yeniden deneme öncesi (dakikalık pencere)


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
    basliklar = {"User-Agent": "lonca-once-var-mi", **(basliklar or {})}
    istek = urllib.request.Request(url, headers=basliklar)  # noqa: S310  # yalnız https (üstte)
    try:
        with urllib.request.urlopen(istek, timeout=ZAMAN_ASIMI) as cevap:  # noqa: S310  # yalnız https
            govde = cevap.read(azami + 1)
    except (OSError, ValueError, http.client.HTTPException) as hata:  # IncompleteRead dahil
        tur = Uygulanamaz if str(hata).startswith(REDDEDILDI) else Taranamadi
        raise tur(str(hata)[:120] or type(hata).__name__) from hata
    if len(govde) > azami:
        raise Taranamadi(f"cevap {azami} baytı aşıyor")
    return govde


def github(yol: str, parametre: dict[str, str | int] | None = None, ham: bool = False) -> str:
    """GitHub REST GET. `gh` varsa onunla (girişli, oran sınırı yüksek); yoksa anahtarsız. Arama
    çağrıları arasında `ARAMA_ARALIGI` beklenir (kota baştan önlenir); kota yine aşılırsa (aynı
    kimliği başka süreç de kullanır) `KOTA_BEKLEME` bekleyip bir kez yeniden denenir."""
    try:
        return _github(yol, parametre or {}, ham)
    except Taranamadi as hata:
        if not yol.startswith("search/") or "rate limit" not in str(hata).lower():
            raise
    time.sleep(KOTA_BEKLEME)
    return _github(yol, parametre or {}, ham)


def _github(yol: str, parametre: dict[str, str | int], ham: bool) -> str:
    if yol.startswith("search/"):
        time.sleep(max(0.0, ARAMA["son"] + ARAMA_ARALIGI - time.monotonic()))
        ARAMA["son"] = time.monotonic()
    kabul = "application/vnd.github.raw" if ham else "application/vnd.github+json"
    if kurulu():
        arg = ["api", "-X", "GET", yol, "-H", f"Accept: {kabul}"]
        for ad, deger in parametre.items():
            arg += ["-f", f"{ad}={deger}"]
        try:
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
    except ValueError as hata:
        raise Taranamadi("JSON ayrıştırılamadı") from hata
    if not isinstance(veri, tur):
        raise Taranamadi("cevap beklenen biçimde değil")
    return veri
