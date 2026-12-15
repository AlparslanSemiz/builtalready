"""Anahtarsız ağ okuması: HTTPS GET ve GitHub REST (`gh` kuruluysa onunla). Her hata `Taranamadi`
olur; değer uydurulmaz. Kabuk açılmaz: `gh` yalnız `omurga/baglayicilar/github.py` üzerinden,
liste argümanıyla çağrılır."""

import dataclasses
import http.client
import json
import math
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from omurga.ag_acici import ACICI, SON_TARIH
from omurga.baglayicilar.github import gh, kurulu

ZAMAN_ASIMI, GOVDE_AZAMI = 20, 2 * 1024 * 1024  # saniye; bayt (aşan cevap taranamadı)
# saniye: istek başına toplam süre (bağlantı, başlık ve gövde; büyük gövdede her MB sınırı için
# +1 sn). Her soket okuması kalan süreyle sınırlı: bayt damlatan sunucu koşuyu asılı tutamaz.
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
    ulasilamaz: bool = False  # `rate_limit` ağ ya da sunucu hatası verdi: aralıkla beklenmez


ARAMA = Kota()


class Taranamadi(Exception):
    """Kaynağa ulaşılamadı ya da cevabı ayrıştırılamadı; `bekle`: sunucunun Retry-After'ı (sn)."""

    def __init__(self, ileti: str, bekle: float | None = None) -> None:
        super().__init__(ileti)
        self.bekle = bekle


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
    try:
        with ESZAMAN:  # süre sırayı bekledikten sonra başlar
            son_tarih = time.monotonic() + ISTEK_SURESI + azami / (1 << 20)
            SON_TARIH.deger = son_tarih
            with ACICI.open(istek, timeout=ZAMAN_ASIMI) as cevap:
                govde = _sureli_oku(cevap, azami, son_tarih)
    except TimeoutError as hata:
        raise Taranamadi("süre doldu") from hata
    except (OSError, ValueError, http.client.HTTPException) as hata:  # IncompleteRead dahil
        tur = Uygulanamaz if str(hata).startswith(REDDEDILDI) else Taranamadi
        raise tur(str(hata)[:120] or type(hata).__name__, _retry_after(hata)) from hata
    if len(govde) > azami:
        raise Taranamadi(f"cevap {azami} baytı aşıyor")
    return govde


def _retry_after(hata: BaseException) -> float | None:
    """HTTP hatasının Retry-After başlığı (saniye); yoksa ya da sayı değilse None."""
    deger = hata.headers.get("Retry-After") if isinstance(hata, urllib.error.HTTPError) else None
    return float(deger) if deger and str(deger).strip().isdigit() else None


def _kota_mi(yol: str, hata: Taranamadi) -> bool:
    """Kota hatası: aramada 'rate limit'; her yolda 429 ve ikincil kota ('secondary rate limit')."""
    ileti = str(hata).lower()
    arama = yol.startswith("search/") and "rate limit" in ileti
    return arama or "429" in ileti or "secondary rate limit" in ileti


def bekle(sure: float) -> None:
    """Kota uykusu: önce stderr'e neden ve süre (kullanıcı sessiz beklemesin)."""
    if sure > 0:
        print(f"GitHub kotası: {math.ceil(sure)} sn bekleniyor", file=sys.stderr)
        time.sleep(sure)


def _sureli_oku(cevap: Any, azami: int, son_tarih: float) -> bytes:  # HTTP cevabı (okunabilir)
    """Gövde parça parça (`read1`: tek soket okuması, gelen kadar), en çok `azami` + 1 bayt;
    `son_tarih` (monotonic) geçerse `Taranamadi`."""
    parcalar, boyut = [], 0
    oku = getattr(cevap, "read1", cevap.read)
    while boyut <= azami and (parca := oku(min(PARCA, azami + 1 - boyut))):
        parcalar.append(parca)
        boyut += len(parca)
        if time.monotonic() > son_tarih:
            raise Taranamadi("süre doldu (gövde okunurken)")
    return b"".join(parcalar)


def github(yol: str, parametre: dict[str, str | int] | None = None, ham: bool = False) -> str:
    """GitHub REST GET. `gh` varsa onunla (girişli, oran sınırı yüksek); yoksa anahtarsız. Arama
    çağrısı kotadan hak alır (`_arama_izni`: kota baştan önlenir, eşzamanlı çağrılar sırayla hak
    alır); kota yine aşılırsa (aynı kimliği başka süreç de kullanır; 429 ve ikincil kota her
    yolda) Retry-After (en çok `KOTA_TAVANI`) ya da `KOTA_BEKLEME` bekleyip bir kez yeniden
    denenir."""
    try:
        return _github(yol, parametre or {}, ham)
    except Taranamadi as hata:
        if not _kota_mi(yol, hata):
            raise
        sure = KOTA_BEKLEME if hata.bekle is None else min(KOTA_TAVANI, hata.bekle)
    with ARAMA_KILIDI:
        ARAMA.sifir = 0.0  # sunucuyla çelişti: kota bir sonraki aramada yeniden okunur
    bekle(sure)
    return _github(yol, parametre or {}, ham)


def _kotayi_oku() -> None:
    """Arama kotasını sunucudan okur (`rate_limit` kotaya sayılmaz); okunamazsa bir dakika
    boyunca bilinmiyor sayılır: cevap biçim dışıysa çağrılar `ARAMA_ARALIGI` arayla, ağ ya da
    sunucu hatasıysa beklemeden (aramalar da büyük olasılıkla düşer; boşuna beklenmez)."""
    try:
        arama = json_oku(_github("rate_limit", {}, False))["resources"]["search"]
        ARAMA.kalan, ARAMA.sifir = int(arama["remaining"]), float(arama["reset"])
        ARAMA.ulasilamaz = False
    except Taranamadi:
        ARAMA.kalan, ARAMA.sifir, ARAMA.ulasilamaz = None, time.time() + 60, True
    except BICIM_HATASI:
        ARAMA.kalan, ARAMA.sifir, ARAMA.ulasilamaz = None, time.time() + 60, False


def _arama_izni() -> None:
    """Arama kotasından bir hak alır: pencere yenilendiyse kota yeniden okunur; hak kalmadıysa
    sıfırlanma beklenir (en çok `KOTA_TAVANI`); kota bilinmiyorsa eski aralıkla beklenir (kota
    sunucusuna ulaşılamıyorsa beklenmez). Her uykudan önce stderr'e satır (`bekle`)."""
    with ARAMA_KILIDI:
        if time.time() >= ARAMA.sifir:
            _kotayi_oku()
        if ARAMA.kalan is not None and ARAMA.kalan <= 0:
            bekle(min(KOTA_TAVANI, max(0.0, ARAMA.sifir - time.time() + 1)))
            _kotayi_oku()
        if ARAMA.kalan is not None:
            ARAMA.kalan -= 1
        elif not ARAMA.ulasilamaz:
            bekle(max(0.0, ARAMA.son + ARAMA_ARALIGI - time.monotonic()))
            ARAMA.son = time.monotonic()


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
            neden = _gh_nedeni(hata)
            tur = Uygulanamaz if any(k in neden for k in REDDEDILDI) else Taranamadi
            raise tur(f"{neden} (gh api {yol})"[:160]) from hata  # önce neden: kesme yutmasın
    sorgu = f"?{urllib.parse.urlencode(parametre)}" if parametre else ""
    return getir(f"https://api.github.com/{yol}{sorgu}", {"Accept": kabul})


def _gh_nedeni(hata: BaseException) -> str:
    """`gh` hatasının nedeni, komut satırı olmadan: zaman aşımı, gh'nin stderr'i ya da ileti."""
    if isinstance(hata, subprocess.TimeoutExpired):
        return f"zaman aşımı ({ZAMAN_ASIMI} sn)"
    return " ".join(str(getattr(hata, "stderr", "") or hata).split())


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
