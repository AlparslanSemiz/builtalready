"""Süre sınırlı HTTPS açıcısı (`omurga.ag.getir_bayt` kullanır): `urlopen`'un aynısı (yönlendirme,
vekil, TLS doğrulaması), yalnız bağlantı beklemesi ve her soket okuması (durum satırı, başlık,
gövde) isteğin kalan mutlak süresiyle sınırlı (`SON_TARIH`). Soket zaman aşımı tek okumaya bakar;
bayt damlatan sunucu isteği böyle asılı tutamaz."""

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


class _SureliOkuyucu(io.RawIOBase):
    """Soket okuması: her `recv` isteğin kalan süresiyle sınırlı (başlık ve gövde)."""

    def __init__(self, soket: Any) -> None:  # socket ya da SSLSocket
        super().__init__()
        self.soket, self.ham = soket, soket.makefile("rb", buffering=0)

    def readable(self) -> bool:
        return True

    def readinto(self, tampon: Any) -> int | None:  # yazılabilir bellek görünümü
        self.soket.settimeout(_kalan())
        return self.ham.readinto(tampon)

    def close(self) -> None:
        self.ham.close()
        super().close()


class _SureliCevap(http.client.HTTPResponse):
    """HTTP cevabı; durum satırı, başlıklar ve gövde `_SureliOkuyucu`'dan okunur."""

    def __init__(self, sock: Any, *arg: Any, **ad: Any) -> None:
        super().__init__(sock, *arg, **ad)
        self.fp.close()  # soketin kendi okuyucusu (kapanış sayımı düşer; soket açık kalır)
        self.fp = io.BufferedReader(_SureliOkuyucu(sock))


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


ACICI = urllib.request.build_opener(_SureliHTTPS())  # urlopen'un aynısı; yalnız süre sınırlı
