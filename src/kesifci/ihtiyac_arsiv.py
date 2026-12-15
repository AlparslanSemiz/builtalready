"""İhtiyaç metni kurucusunun arşiv açıcısı (`kesif_ihtiyac_kur`): indirilen Debian `.xz`/`.bz2` ve
tldr zip'i güvenilmeyen veridir. Yalnız bellekte açılır (diske üye yazılmaz); sıkıştırılmış ve
açılmış boyut, xz çözücü belleği, zip üye sayısı ve toplam açılım sınırlı; şifreli ve desteklenmeyen
yöntemli üye reddedilir; hata iletisi dış metin (üye adı) taşımaz, yalnız hata sınıfı adı."""

import bz2
import io
import lzma
import zipfile
import zlib
from collections.abc import Iterator

from omurga import kesif_tarif
from omurga.ag import Taranamadi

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
)
ZIP_YONTEMLERI = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})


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
        with zipfile.ZipFile(io.BytesIO(veri)) as arsiv:
            yield from _sayfalar(arsiv)
    except ZIP_HATALARI as hata:
        raise Taranamadi(f"tldr arşivi bozuk ({type(hata).__name__})") from hata


def _sayfalar(arsiv: zipfile.ZipFile) -> Iterator[tuple[str, str]]:
    uyeler, toplam = arsiv.infolist(), 0
    if len(uyeler) > TLDR_UYE_AZAMI:
        raise Taranamadi("tldr arşivinde üye sayısı sınırı aşıyor")
    for uye in uyeler:
        sayfa = _uye_oku(arsiv, uye)
        if not sayfa:
            continue
        toplam += len(sayfa[1])
        if toplam > TLDR_TOPLAM_AZAMI:
            raise Taranamadi("tldr arşivi toplam açılım sınırını aşıyor")
        yield sayfa


def _uye_oku(arsiv: zipfile.ZipFile, uye: zipfile.ZipInfo) -> tuple[str, str] | None:
    m = kesif_tarif.TLDR_YOLU.fullmatch(uye.filename)
    if not m or uye.is_dir() or uye.flag_bits & 1 or uye.compress_type not in ZIP_YONTEMLERI:
        return None  # şifreli ya da desteklenmeyen yöntem reddedilir
    with arsiv.open(uye) as dosya:
        govde = dosya.read(TLDR_SAYFA_AZAMI + 1)
    return (
        (m.group(1), govde.decode("utf-8", "replace")) if len(govde) <= TLDR_SAYFA_AZAMI else None
    )
