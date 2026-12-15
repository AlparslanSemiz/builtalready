"""İhtiyaç metni arşiv açıcısı: güvenilmeyen zip ve xz sınırlı açılır (üye sayısı, toplam açılım,
xz çözücü belleği); bozuk, şifreli ya da bilinmeyen yöntemli üye düşürmez ve dış metin sızdırmaz."""

import io
import lzma
import struct
import zipfile

import pytest

from omurga.kesif import ihtiyac_arsiv as arsiv
from omurga.kesif._dis import Taranamadi


def _zip(uyeler: dict[str, str], yontem: int = zipfile.ZIP_DEFLATED) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", yontem) as z:
        for ad, metin in uyeler.items():
            z.writestr(ad, metin)
    return tampon.getvalue()


def test_uye_adi_kalibin_tamamina_uymali():
    veri = _zip({"kotu/pages.en/common/a.md": "> x", "pages.en/common/b.md": "> y"})
    assert [k for k, _ in arsiv.tldr_sayfalari(veri)] == ["b"]  # search değil fullmatch


def test_toplam_acilim_ve_uye_sayisi_siniri(monkeypatch):
    veri = _zip({f"pages.en/c/k{i}.md": "> " + "a" * 1000 for i in range(10)})
    monkeypatch.setattr(arsiv, "TLDR_TOPLAM_AZAMI", 5000)
    sayfalar = arsiv.tldr_sayfalari(veri)
    assert len(next(sayfalar)[1]) == 1002  # akışla: sayfa sayfa
    with pytest.raises(Taranamadi, match="toplam açılım"):
        list(sayfalar)
    monkeypatch.setattr(arsiv, "TLDR_TOPLAM_AZAMI", 1 << 20)
    monkeypatch.setattr(arsiv, "TLDR_UYE_AZAMI", 3)
    with pytest.raises(Taranamadi, match="üye sayısı"):
        list(arsiv.tldr_sayfalari(veri))


def _bozuk(tur: str) -> bytes:
    v = bytearray(_zip({"pages.en/common/GIZLI-UYE.md": "> Interactive filter.\n" * 50}))
    cd = v.rfind(b"PK\x01\x02")
    if tur == "deflate":  # sıkışık akışın başı bozulur (CRC değil)
        bas = 30 + struct.unpack("<H", v[26:28])[0] + struct.unpack("<H", v[28:30])[0]
        v[bas : bas + 2] = b"\xff\xff"
    elif tur == "sifreli":
        v[6] |= 1
        v[cd + 8] |= 1
    else:  # bilinmeyen sıkıştırma yöntemi
        v[8] = v[cd + 10] = 99
    return bytes(v)


@pytest.mark.parametrize("tur", ["deflate", "sifreli", "yontem"])
def test_bozuk_sifreli_bilinmeyen_uye_sabit_iletiyle(tur):
    try:
        assert list(arsiv.tldr_sayfalari(_bozuk(tur))) == []  # şifreli/bilinmeyen: üye reddedilir
    except Taranamadi as hata:  # bozuk akış: sabit ileti, üye adı yok
        assert tur == "deflate" and "GIZLI" not in str(hata)


def test_xz_cozucu_bellegi_sinirli(monkeypatch):
    veri = lzma.compress(b"Package: x\n" * 10)  # varsayılan ön ayar ≈ 9 MB çözücü belleği
    assert arsiv.ac(veri, lzma.LZMADecompressor(memlimit=arsiv.XZ_BELLEK)).startswith("Package")
    with pytest.raises(Taranamadi, match="açılamadı"):
        arsiv.ac(veri, lzma.LZMADecompressor(memlimit=1 << 20))
