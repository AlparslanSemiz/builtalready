"""İhtiyaç metni kurucusunun arşiv açıcısı (`ihtiyac_kur`): indirilen Debian `.xz`/`.bz2` ve
tldr zip'i güvenilmeyen veridir. Yalnız bellekte açılır (diske üye yazılmaz); sıkıştırılmış ve
açılmış boyut, xz çözücü belleği, zip üye sayısı (ZipFile açılmadan, `uye_sayisi`) ve toplam açılım
(ham bayt) sınırlı; şifreli ve desteklenmeyen yöntemli üye reddedilir; hata iletisi dış metin (üye
adı) taşımaz, yalnız hata sınıfı adı."""

import bz2
import io
import lzma
import struct
import zipfile
import zlib
from collections.abc import Iterator

from omurga.kesif import tarif as kt
from omurga.kesif._dis import Taranamadi

ACIK_AZAMI = 256 << 20  # açılmış Debian dosyası (bayt; Sources ≈ 60 MB)
XZ_BELLEK = (
    128 << 20
)  # xz çözücü belleği (Debian varsayılanı 8 MB sözlük; bz2 kendiliğinden ≤ 4 MB)
TLDR_SAYFA_AZAMI, TLDR_TOPLAM_AZAMI = (
    64 << 10,
    64 << 20,
)  # sayfa ve toplam açılan (bayt; gerçek ≈ 10 MB)
TLDR_UYE_AZAMI = 100_000  # zip üye sayısı (gerçek ≈ 51 bin, bütün diller)
ZIP_HATALARI = (
    zipfile.BadZipFile,
    OSError,
    EOFError,
    zlib.error,
    RuntimeError,
    NotImplementedError,
    struct.error,
)
ZIP_YONTEMLERI = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
EOCD, ZIP64_KONUM, ZIP64_EOCD, MERKEZ = b"PK\x05\x06", b"PK\x06\x07", b"PK\x06\x06", b"PK\x01\x02"


def ac(veri: bytes, acici: "bz2.BZ2Decompressor | lzma.LZMADecompressor") -> str:
    """Sıkıştırılmış gövdeyi en çok `ACIK_AZAMI` bayta açar; aşan ya da yarım arşiv `Taranamadi`."""
    try:
        acik = acici.decompress(veri, ACIK_AZAMI)
    except (OSError, EOFError, lzma.LZMAError, MemoryError) as hata:
        raise Taranamadi(f"arşiv açılamadı ({type(hata).__name__})") from hata
    if not acici.eof:
        raise Taranamadi("arşiv yarım ya da açılmış boyut sınırı aşıyor")
    return acik.decode("utf-8", "replace")


def tldr_sayfalari(veri: bytes) -> Iterator[tuple[str, str]]:
    """Zip'teki İngilizce sayfalar, akışla: (komut, metin). Yalnız `TLDR_YOLU` kalıbına tam uyan ad
    (yol kaçışı yok), sıkıştırmasız ya da deflate, şifresiz üye; sınır aşımı `Taranamadi`."""
    try:
        uye_sayisi(veri, TLDR_UYE_AZAMI)  # ZipFile merkez dizini belleğe almadan önce
        with zipfile.ZipFile(io.BytesIO(veri)) as arsiv:
            yield from _sayfalar(arsiv)
    except ZIP_HATALARI as hata:
        raise Taranamadi(f"tldr arşivi bozuk ({type(hata).__name__})") from hata


def _merkez_dizin(veri: bytes) -> tuple[int, int, int]:
    """(üye sayısı, merkez dizinin başı, boyutu): EOCD kaydından (Zip64'te onun kaydından)."""
    son = veri.rfind(EOCD, max(0, len(veri) - 22 - 0xFFFF))
    if son < 0 or len(veri) < son + 22:
        raise Taranamadi("tldr arşivi bozuk (merkez dizin sonu yok)")
    sayi, boyut = struct.unpack_from("<HI", veri, son + 10)
    if sayi != 0xFFFF:
        return sayi, son - boyut, boyut
    konum = son - 20  # Zip64: konum kaydı EOCD'nin hemen önünde
    kayit = struct.unpack_from("<Q", veri, konum + 8)[0] if konum >= 0 else -1
    if veri[konum : konum + 4] != ZIP64_KONUM or veri[kayit : kayit + 4] != ZIP64_EOCD:
        raise Taranamadi("tldr arşivi bozuk (Zip64 kaydı yok)")
    sayi, boyut = struct.unpack_from("<QQ", veri, kayit + 32)
    return sayi, kayit - boyut, boyut


def uye_sayisi(veri: bytes, azami: int) -> int:
    """Zip üye sayısı `ZipFile` açılmadan (üye nesnesi kurulmaz): EOCD'deki sayı ve merkez dizin
    başlıklarının sayımı (EOCD'nin söylediğinden çok başlık taşıyan arşiv de); `azami`yı aşan ya
    da bozuk dizin `Taranamadi`."""
    sayi, konum, boyut = _merkez_dizin(veri)
    if sayi > azami:
        raise Taranamadi("tldr arşivinde üye sayısı sınırı aşıyor")
    sayac, bitis = 0, konum + boyut
    while 0 <= konum < bitis:
        if veri[konum : konum + 4] != MERKEZ or konum + 46 > len(veri):
            raise Taranamadi("tldr arşivi bozuk (merkez dizin başlığı)")
        ad, ek, yorum = struct.unpack_from("<HHH", veri, konum + 28)
        konum, sayac = konum + 46 + ad + ek + yorum, sayac + 1
        if sayac > azami:
            raise Taranamadi("tldr arşivinde üye sayısı sınırı aşıyor")
    return sayac


def _sayfalar(arsiv: zipfile.ZipFile) -> Iterator[tuple[str, str]]:
    toplam = 0
    for uye in arsiv.infolist():
        sayfa = _uye_oku(arsiv, uye)
        if not sayfa:
            continue
        toplam += len(sayfa[1])  # ham bayt: çözülmüş metnin harf sayısı değil
        if toplam > TLDR_TOPLAM_AZAMI:
            raise Taranamadi("tldr arşivi toplam açılım sınırını aşıyor")
        yield sayfa[0], sayfa[1].decode("utf-8", "replace")


def _uye_oku(arsiv: zipfile.ZipFile, uye: zipfile.ZipInfo) -> tuple[str, bytes] | None:
    m = kt.TLDR_YOLU.fullmatch(uye.filename)
    if not m or uye.is_dir() or uye.flag_bits & 1 or uye.compress_type not in ZIP_YONTEMLERI:
        return None  # şifreli ya da desteklenmeyen yöntem reddedilir
    with arsiv.open(uye) as dosya:
        govde = dosya.read(TLDR_SAYFA_AZAMI + 1)
    return (m.group(1), govde) if len(govde) <= TLDR_SAYFA_AZAMI else None
