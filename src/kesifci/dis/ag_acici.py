"""Süre sınırlı HTTPS açıcısı (`omurga.ag.getir_bayt` kullanır): `urlopen`'un aynısı (yönlendirme,
vekil, TLS doğrulaması), yalnız bağlantı beklemesi ve her soket okuması (durum satırı, başlık,
gövde) isteğin kalan mutlak süresiyle sınırlı (`SON_TARIH`). Soket zaman aşımı tek okumaya bakar;
bayt damlatan sunucu isteği böyle asılı tutamaz."""

import functools
import http.client
import io
import ssl
import threading
import time
import urllib.request
from typing import Any

SON_TARIH = threading.local()  # bu iş parçacığındaki isteğin son anı (monotonic; açan kurar)


def _kalan() -> float:
    """İsteğin kalan süresi (sn); dolduysa `TimeoutError` (OSError: `Taranamadi` olur)."""
    kalan = getattr(SON_TARIH, "deger", 0.0) - time.monotonic()
    if kalan <= 0:
        raise TimeoutError("süre doldu")
    return kalan


def _sureli_okuyucu(soket: Any) -> io.BufferedReader:  # socket ya da SSLSocket
    """Soketin kendi okuyucusu (kapanış sayımı onunki), her `recv` isteğin kalan süresiyle
    sınırlı (başlık ve gövde)."""
    ham = soket.makefile("rb", buffering=0)
    asil = ham.readinto

    def readinto(tampon: Any) -> int | None:  # yazılabilir bellek görünümü
        soket.settimeout(_kalan())
        return asil(tampon)

    ham.readinto = readinto
    return io.BufferedReader(ham)


class _SureliCevap(http.client.HTTPResponse):
    """HTTP cevabı; durum satırı, başlıklar ve gövde `_sureli_okuyucu`'dan okunur."""

    def __init__(self, sock: Any, *arg: Any, **ad: Any) -> None:
        super().__init__(sock, *arg, **ad)
        self.fp.close()  # soketin kendi okuyucusu (kapanış sayımı düşer; soket açık kalır)
        self.fp = _sureli_okuyucu(sock)


class _SureliBaglanti(http.client.HTTPSConnection):
    """HTTPS bağlantısı: bağlantı beklemesi kalan süreyle, cevap `_SureliCevap`."""

    response_class = _SureliCevap

    def connect(self) -> None:
        self.timeout = _kalan()
        super().connect()


class _SureliHTTPS(urllib.request.HTTPSHandler):
    """HTTPS işleyicisi: bağlantı `_SureliBaglanti`; TLS doğrulaması `urlopen`'unkiyle aynı."""

    def __init__(self) -> None:
        self.baglam = ssl.create_default_context()
        self.baglam.set_alpn_protocols(["http/1.1"])
        super().__init__(context=self.baglam)

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_SureliBaglanti, req, context=self.baglam)


class Acici:
    """`urlopen`'un açıcısının aynısı, yalnız süre sınırlı; işleyici zinciri ilk istekte kurulur
    (macOS'ta sistem vekil ayarını okumak iş parçacığı açar: içe almada açılmasın)."""

    @functools.cached_property
    def ic(self) -> urllib.request.OpenerDirector:
        """Kurulmuş işleyici zinciri (`_SureliHTTPS` ve urllib'in varsayılanları)."""
        return urllib.request.build_opener(_SureliHTTPS())

    def open(self, istek: urllib.request.Request, timeout: float) -> Any:  # HTTP cevabı
        """`OpenerDirector.open` gibi (yönlendirme, vekil, hata işleyicileri)."""
        return self.ic.open(istek, timeout=timeout)


ACICI = Acici()
