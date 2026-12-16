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
# zip üye sayısı (gerçek ≈ 51 bin, bütün diller); Zip64'süz arşiv en çok 65.534 üye taşır (daha
# çoğu Zip64 ister, o ayrıca reddedilir): sınır bunun altında olmalı, yoksa hiç devreye girmez
TLDR_UYE_AZAMI = 60_000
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
EOCD, ZIP64_KONUM, MERKEZ = b"PK\x05\x06", b"PK\x06\x07", b"PK\x01\x02"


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
        sayi = uye_sayisi(veri, TLDR_UYE_AZAMI)  # ZipFile merkez dizini belleğe almadan önce
        with zipfile.ZipFile(io.BytesIO(veri)) as arsiv:
            if len(arsiv.infolist()) != sayi:  # çift denetim: zipfile başka kayıt okuduysa
                raise Taranamadi("tldr arşivi bozuk (üye sayısı ayrışıyor)")
            yield from _sayfalar(arsiv)
    except ZIP_HATALARI as hata:
        raise Taranamadi(f"tldr arşivi bozuk ({type(hata).__name__})") from hata


def _merkez_dizin(veri: bytes) -> tuple[int, int, int]:
    """(üye sayısı, merkez dizinin başı, boyutu) EOCD kaydından. tldr arşivi Zip64 gerektirmez:
    Zip64 konum kaydı taşıyan ya da sayısı/boyutu Zip64 işaretli arşiv reddedilir (zipfile Zip64
    kaydını her zaman arar; iki ayrıştırıcı ayrı kayıt okumasın)."""
    son = veri.rfind(EOCD, max(0, len(veri) - 22 - 0xFFFF))
    if son < 0 or len(veri) < son + 22:
        raise Taranamadi("tldr arşivi bozuk (merkez dizin sonu yok)")
    sayi, boyut = struct.unpack_from("<HI", veri, son + 10)
    if sayi == 0xFFFF or boyut == 0xFFFFFFFF or veri[max(0, son - 20) : son - 16] == ZIP64_KONUM:
        raise Taranamadi(
            "tldr arşivi Zip64 (65.534 üyeyi ya da 4 GB merkez dizini aşıyor; desteklenmiyor)"
        )
    if boyut > son:
        raise Taranamadi("tldr arşivi bozuk (merkez dizin boyutu)")
    return sayi, son - boyut, boyut


def uye_sayisi(veri: bytes, azami: int) -> int:
    """Zip üye sayısı `ZipFile` açılmadan (üye nesnesi kurulmaz): EOCD'deki sayı ve merkez dizin
    başlıklarının sayımı; başlıklar EOCD'ye kadar olan bölgeyi tam kaplamalı ve sayısı EOCD'ninkiyle
    aynı olmalı. `azami`yı aşan, çelişen ya da bozuk dizin `Taranamadi`."""
    sayi, konum, boyut = _merkez_dizin(veri)
    if sayi > azami:
        raise Taranamadi("tldr arşivinde üye sayısı sınırı aşıyor")
    sayac, bitis = 0, konum + boyut
    while konum < bitis:
        if veri[konum : konum + 4] != MERKEZ or konum + 46 > bitis:
            raise Taranamadi("tldr arşivi bozuk (merkez dizin başlığı)")
        ad, ek, yorum = struct.unpack_from("<HHH", veri, konum + 28)
        konum, sayac = konum + 46 + ad + ek + yorum, sayac + 1
        if sayac > azami:
            raise Taranamadi("tldr arşivinde üye sayısı sınırı aşıyor")
    if konum != bitis or sayac != sayi:
        raise Taranamadi("tldr arşivi bozuk (merkez dizin EOCD ile çelişiyor)")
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
