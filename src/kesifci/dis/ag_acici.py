"""Süre sınırlı HTTPS açıcısı (`kesifci.dis.ag.getir_bayt` kullanır): urllib'in varsayılan
işleyicileri (vekil, TLS doğrulaması: `ssl.create_default_context`), yalnız isteğin kalan mutlak
süresi (`SON_TARIH`) her adımda yeniden hesaplanır: DNS çözümü, her adres denemesi, TLS el
sıkışması, gönderim ve her soket okuması (durum satırı, başlık, gövde). Bayt damlatan sunucu ya da
takılan DNS isteği böyle asılı tutamaz. Yönlendirme yalnız HTTPS'e: http, ftp reddedilir (süre
sınırı ve TLS yalnız HTTPS yolunda; açıcıda başka şemanın işleyicisi yok). Bilinçli seçim:
`urllib.request.install_opener` ile kurulmuş açıcı kullanılmaz; vekil yalnız
`urllib.request.getproxies`'ten (ortam değişkenleri, macOS'ta sistem ayarı)."""

import functools
import http.client
import io
import socket
import ssl
import threading
import time
import urllib.request
from concurrent.futures import Future
from typing import Any

SON_TARIH = threading.local()  # bu iş parçacığındaki isteğin son anı (monotonic; açan kurar)


def _kalan() -> float:
    """İsteğin kalan süresi (sn); dolduysa `TimeoutError` (OSError: `Taranamadi` olur)."""
    kalan = getattr(SON_TARIH, "deger", 0.0) - time.monotonic()
    if kalan <= 0:
        raise TimeoutError("süre doldu")
    return kalan


def _coz(sunucu: str, kapi: int) -> list[Any]:  # getaddrinfo kayıtları
    """DNS çözümü kalan süreyle sınırlı: `getaddrinfo` zaman aşımı almaz, ayrı (daemon) iş
    parçacığında koşar; süre dolarsa `TimeoutError` (takılan çözüm kendi başına biter)."""
    gelecek: Future[list[Any]] = Future()

    def coz() -> None:
        try:
            gelecek.set_result(socket.getaddrinfo(sunucu, kapi, type=socket.SOCK_STREAM))
        except OSError as hata:
            gelecek.set_exception(hata)

    threading.Thread(target=coz, daemon=True).start()
    return gelecek.result(timeout=_kalan())


def _baglan(
    adres: tuple[str, int], _sure: float | None, kaynak: tuple[str, int] | None = None
) -> socket.socket:
    """`socket.create_connection` gibi (`HTTPConnection` imzası; verilen süre yok sayılır): her
    adres denemesi kalan süreyle (süre dolunca durur); bağlanan soketin süresi yeniden kalana
    çekilir (TLS el sıkışması hemen sonra, tamamı bu süreyle: CPython `_ssl`)."""
    son_hata: OSError = OSError(f"adres çözülemedi: {adres[0]}")
    for aile, tur, protokol, _, hedef in _coz(*adres):
        sure = _kalan()
        soket = socket.socket(aile, tur, protokol)
        try:
            soket.settimeout(sure)
            if kaynak:
                soket.bind(kaynak)
            soket.connect(hedef)
        except OSError as hata:
            soket.close()
            son_hata = hata
            continue
        soket.settimeout(_kalan())
        return soket
    raise son_hata


def _sureli_okuyucu(soket: Any) -> io.BufferedReader:  # socket ya da SSLSocket
    """Soketin kendi okuyucusu (kapanış sayımı onunki), her `recv` isteğin kalan süresiyle
    sınırlı (başlık ve gövde); okumadan sonra da süre kalana çekilir (vekil tünelinin cevabından
    sonraki TLS el sıkışması eski süreyle başlamasın)."""
    ham = soket.makefile("rb", buffering=0)
    asil = ham.readinto

    def readinto(tampon: Any) -> int | None:  # yazılabilir bellek görünümü
        soket.settimeout(_kalan())
        okunan = asil(tampon)
        soket.settimeout(_kalan())
        return okunan

    ham.readinto = readinto
    return io.BufferedReader(ham)


class _SureliCevap(http.client.HTTPResponse):
    """HTTP cevabı; durum satırı, başlıklar ve gövde `_sureli_okuyucu`'dan okunur."""

    def __init__(self, sock: Any, *arg: Any, **ad: Any) -> None:
        super().__init__(sock, *arg, **ad)
        self.fp.close()  # soketin kendi okuyucusu (kapanış sayımı düşer; soket açık kalır)
        self.fp = _sureli_okuyucu(sock)


class _SureliBaglanti(http.client.HTTPSConnection):
    """HTTPS bağlantısı: DNS ve adres denemeleri `_baglan`, el sıkışması ve gönderim kalan
    süreyle; cevap (vekil tünelininki de) `_SureliCevap`."""

    response_class = _SureliCevap

    def __init__(self, *arg: Any, **ad: Any) -> None:
        super().__init__(*arg, **ad)
        vars(self)["_create_connection"] = _baglan  # `HTTPConnection.connect` bununla bağlanır

    def connect(self) -> None:
        super().connect()
        self.sock.settimeout(_kalan())  # el sıkışmasından sonra: gönderim kalan süreyle


class _SureliHTTPS(urllib.request.HTTPSHandler):
    """HTTPS işleyicisi: bağlantı `_SureliBaglanti`; TLS doğrulaması `urlopen`'unkiyle aynı."""

    def __init__(self) -> None:
        self.baglam = ssl.create_default_context()
        self.baglam.set_alpn_protocols(["http/1.1"])
        super().__init__(context=self.baglam)

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_SureliBaglanti, req, context=self.baglam)


# `build_opener`'ın varsayılanları, http, ftp, file ve data açıcıları olmadan: başka şemaya
# yönlendirme `UnknownHandler`'da hata (`URLError: unknown url type`)
ISLEYICILER = (
    urllib.request.ProxyHandler,
    urllib.request.UnknownHandler,
    urllib.request.HTTPDefaultErrorHandler,
    urllib.request.HTTPRedirectHandler,
    urllib.request.HTTPErrorProcessor,
    _SureliHTTPS,
)


class Acici:
    """Süre sınırlı açıcı; işleyici zinciri ilk istekte kurulur (macOS'ta sistem vekil ayarını
    okumak iş parçacığı açar: içe almada açılmasın)."""

    @functools.cached_property
    def ic(self) -> urllib.request.OpenerDirector:
        """Kurulmuş işleyici zinciri (`ISLEYICILER`; kurulu açıcı değil)."""
        yonlendirici = urllib.request.OpenerDirector()
        for isleyici in ISLEYICILER:
            yonlendirici.add_handler(isleyici())
        return yonlendirici

    def open(self, istek: urllib.request.Request, timeout: float) -> Any:  # HTTP cevabı
        """`OpenerDirector.open` gibi (yönlendirme, vekil, hata işleyicileri)."""
        return self.ic.open(istek, timeout=timeout)


ACICI = Acici()
