"""Anahtarsız ağ okuması: HTTPS GET ve GitHub REST (`gh` kuruluysa onunla). Her hata `Taranamadi`
olur; değer uydurulmaz. Kabuk açılmaz: `gh` yalnız `omurga/baglayicilar/github.py` üzerinden,
liste argümanıyla çağrılır."""

import http.client
import json
import subprocess
import time
import urllib.parse
import urllib.request

from omurga.baglayicilar.github import gh, kurulu

ZAMAN_ASIMI, GOVDE_AZAMI = 20, 2 * 1024 * 1024  # saniye; bayt (aşan cevap taranamadı)
ARAMA_ARALIGI, ARAMA = 2.1, {"son": 0.0}  # GitHub arama API'si: 30 çağrı/dk; aşılmadan beklenir


class Taranamadi(Exception):
    """Kaynağa ulaşılamadı ya da cevabı ayrıştırılamadı."""


# JSON geçerli ama beklenen şemada değil
BICIM_HATASI = (KeyError, TypeError, AttributeError, ValueError)


def getir(url, basliklar=None):
    """Anahtarsız HTTPS GET; gövdeyi metin döndürür. Her hata ve `GOVDE_AZAMI`'yı aşan gövde
    `Taranamadi`."""
    if not url.startswith("https://"):
        raise Taranamadi("yalnız https")
    basliklar = {"User-Agent": "lonca-once-var-mi", **(basliklar or {})}
    istek = urllib.request.Request(url, headers=basliklar)  # noqa: S310  # yalnız https (üstte)
    try:
        with urllib.request.urlopen(istek, timeout=ZAMAN_ASIMI) as cevap:  # noqa: S310  # yalnız https
            govde = cevap.read(GOVDE_AZAMI + 1)
    except (OSError, ValueError, http.client.HTTPException) as hata:  # IncompleteRead dahil
        raise Taranamadi(str(hata)[:120] or type(hata).__name__) from hata
    if len(govde) > GOVDE_AZAMI:
        raise Taranamadi(f"cevap {GOVDE_AZAMI} baytı aşıyor")
    try:
        return govde.decode("utf-8")
    except UnicodeDecodeError as hata:
        raise Taranamadi("cevap UTF-8 değil") from hata


def github(yol, parametre=None, ham=False):
    """GitHub REST GET. `gh` varsa onunla (girişli, oran sınırı yüksek); yoksa anahtarsız. Arama
    çağrıları arasında `ARAMA_ARALIGI` beklenir (kota baştan önlenir). Metin döndürür."""
    parametre = parametre or {}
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
            raise Taranamadi(f"gh api {yol}: {getattr(hata, 'stderr', '') or hata}"[:160]) from hata
    sorgu = f"?{urllib.parse.urlencode(parametre)}" if parametre else ""
    return getir(f"https://api.github.com/{yol}{sorgu}", {"Accept": kabul})


def json_oku(metin, tur: type = dict):
    """`tur` (nesne ya da liste) beklenen JSON cevabı; ayrıştırılamayan ya da başka türde cevap
    `Taranamadi`."""
    try:
        veri = json.loads(metin)
    except ValueError as hata:
        raise Taranamadi("JSON ayrıştırılamadı") from hata
    if not isinstance(veri, tur):
        raise Taranamadi("cevap beklenen biçimde değil")
    return veri
