"""İhtiyaç metni arşiv açıcısı: güvenilmeyen zip ve xz sınırlı açılır (üye sayısı, toplam açılım,
xz çözücü belleği); bozuk, şifreli ya da bilinmeyen yöntemli üye düşürmez ve dış metin sızdırmaz."""

import bz2
import io
import lzma
import stat
import struct
import tracemalloc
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


def _cok_uyeli(sayi: int) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_STORED) as z:
        for i in range(sayi):
            z.writestr(zipfile.ZipInfo(str(i)), b"")
    return tampon.getvalue()


def test_a05_uye_sayisi_siniri_merkez_dizini_yuklemeden(monkeypatch):
    """Sınırı aşan arşiv, merkez dizinin her üyesi ZipInfo olarak belleğe alınmadan reddedilir
    (EOCD'deki üye sayısı tek okumayla bilinir); 64 MB arşivde ≈ 740k üye olurdu. Sınır
    küçültüldü: 65534'ten çok üye Zip64 ister, o ayrıca reddedilir."""
    monkeypatch.setattr(arsiv, "TLDR_UYE_AZAMI", 30_000)
    veri = _cok_uyeli(50_000)
    tracemalloc.start()
    try:
        with pytest.raises(Taranamadi, match="üye sayısı"):
            list(arsiv.tldr_sayfalari(veri))
        tepe = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert tepe < 2 * len(veri), f"tepe {tepe >> 20} MB, arşiv {len(veri) >> 20} MB"


def test_eocd_sayisini_az_gosteren_arsiv_de_reddedilir(monkeypatch):
    """EOCD'deki sayı yalan (1) olsa da merkez dizin başlıkları sayılır (ZipFile onları sayıya
    değil boyuta göre okur)."""
    monkeypatch.setattr(arsiv, "TLDR_UYE_AZAMI", 50)
    veri = bytearray(_cok_uyeli(80))
    son = veri.rfind(b"PK\x05\x06")
    veri[son + 8 : son + 12] = struct.pack("<HH", 1, 1)
    with pytest.raises(Taranamadi, match="üye sayısı sınırı aşıyor"):
        list(arsiv.tldr_sayfalari(bytes(veri)))
    assert arsiv.uye_sayisi(_cok_uyeli(50), 50) == 50


def test_toplam_acilim_ham_bayttir(monkeypatch):
    """Dört baytlık harf: iki emoji 8 bayttır, 2 harf değil (çözülmüş metin sayılmaz)."""
    monkeypatch.setattr(arsiv, "TLDR_TOPLAM_AZAMI", 6)
    with pytest.raises(Taranamadi, match="toplam açılım"):
        list(arsiv.tldr_sayfalari(_zip({"pages.en/common/e.md": "😀😀"})))


@pytest.mark.parametrize("kirpik", [b"", b"PK\x05\x06" + b"\0" * 4])
def test_merkez_dizin_sonu_olmayan_arsiv_taranamadi(kirpik):
    with pytest.raises(Taranamadi, match="tldr arşivi bozuk"):
        list(arsiv.tldr_sayfalari(b"PK\x03\x04 kesik" + kirpik))


def test_a05_yol_gecisi_ve_bag_uyesi_acilmaz(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bag = "pages.en/common/bag.md"
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for ad, govde in [
            ("../../pages.en/common/kacis.md", b"> x"),
            ("/pages.en/common/mutlak.md", b"> x"),
            ("pages.en/../../../etc/x.md", b"> x"),
            (bag, b"/etc/passwd"),
            ("pages.en/common/iyi.md", b"> iyi"),
        ]:
            z.writestr(ad, govde)
    veri = bytearray(tampon.getvalue())
    cd = veri.find(bag.encode(), veri.find(b"PK\x01\x02")) - 46  # bağ üyesinin merkez başlığı
    assert veri[cd : cd + 4] == b"PK\x01\x02"
    struct.pack_into("<I", veri, cd + 38, (stat.S_IFLNK | 0o777) << 16)  # dış öznitelik: bağ
    sayfalar = dict(arsiv.tldr_sayfalari(bytes(veri)))
    assert set(sayfalar) <= {"iyi", "bag"}
    assert "root:" not in sayfalar.get("bag", "")  # bağ izlenmedi, yalnız metin
    assert list(tmp_path.iterdir()) == []  # diske hiçbir şey açılmadı


def test_a05_xz_ve_bz2_bombasi_sinirda(monkeypatch):
    monkeypatch.setattr(arsiv, "ACIK_AZAMI", 1 << 20)
    sifir = b"\0" * (16 << 20)
    with pytest.raises(Taranamadi):
        arsiv.ac(lzma.compress(sifir), lzma.LZMADecompressor(memlimit=arsiv.XZ_BELLEK))
    with pytest.raises(Taranamadi):
        arsiv.ac(bz2.compress(sifir), bz2.BZ2Decompressor())


def test_a05_xz_cozucu_bellek_siniri():
    filtre = [{"id": lzma.FILTER_LZMA2, "dict_size": 32 << 20}]
    veri = lzma.compress(b"a" * 1000, format=lzma.FORMAT_XZ, filters=filtre)
    with pytest.raises(Taranamadi):
        arsiv.ac(veri, lzma.LZMADecompressor(memlimit=4 << 20))


def test_a05_arsiv_kontrol():
    """Negatif kontrol: sınırsız açıcı (savunmasız) bombayı sonuna kadar açar."""
    acik = bz2.decompress(bz2.compress(b"\0" * (4 << 20)))
    assert len(acik) > (1 << 20)


def _eocd_once_ekle(veri: bytes, ek: bytes) -> bytes:
    son = veri.rfind(b"PK\x05\x06")
    return veri[:son] + ek + veri[son:]


def test_zip64_konum_kaydi_tasiyan_arsiv_reddedilir():
    """EOCD ile Zip64 kayıtları çelişirse zipfile Zip64'ü okur: iki ayrıştırıcı ayrışmasın diye
    Zip64 konum kaydı (EOCD-20'de imza) taşıyan arşiv hiç açılmaz; sahte ofsetli kayıt da."""
    sahte = b"PK\x06\x07" + struct.pack("<IQI", 0, 0, 1)  # Zip64 EOCD'yi yanlış ofsete gösterir
    with pytest.raises(Taranamadi, match="Zip64"):
        list(arsiv.tldr_sayfalari(_eocd_once_ekle(_zip({"pages.en/common/a.md": "> a"}), sahte)))


def test_zip64_isaretli_sayi_ve_gercek_zip64_reddedilir():
    veri = bytearray(_zip({"pages.en/common/a.md": "> a"}))
    son = veri.rfind(b"PK\x05\x06")
    veri[son + 8 : son + 12] = struct.pack("<HH", 0xFFFF, 0xFFFF)
    with pytest.raises(Taranamadi, match="Zip64"):
        list(arsiv.tldr_sayfalari(bytes(veri)))
    with pytest.raises(Taranamadi, match="Zip64"):
        list(arsiv.tldr_sayfalari(_cok_uyeli(0x10000)))  # zipfile gerçekten Zip64 yazar


def test_varsayilan_uye_siniri_zip64_tavaninin_altinda_ve_islek():
    """Sınır Zip64'süz en çok üyeden (65.534) küçük: sınırın bir fazlası Zip64'süz arşivde
    sınırdan reddedilir (denetçi 8: 100.000 sınırı hiç devreye girmiyordu); Zip64 iletisi nedeni
    söyler."""
    assert arsiv.TLDR_UYE_AZAMI < 0xFFFF
    with pytest.raises(Taranamadi, match="üye sayısı sınırı"):
        arsiv.uye_sayisi(_cok_uyeli(arsiv.TLDR_UYE_AZAMI + 1), arsiv.TLDR_UYE_AZAMI)
    with pytest.raises(Taranamadi, match=r"65\.534 üyeyi"):
        arsiv.uye_sayisi(_cok_uyeli(0x10000), arsiv.TLDR_UYE_AZAMI)


def test_merkez_dizin_eocdye_kadar_bolgeyi_tam_kaplamali():
    """Merkez dizin ile EOCD arasına araya giren bayt ya da EOCD'den farklı sayıda başlık: ret."""
    veri = _zip({f"pages.en/common/{i}.md": "> a" for i in range(3)})
    with pytest.raises(Taranamadi, match="bozuk"):
        list(arsiv.tldr_sayfalari(_eocd_once_ekle(veri, b"ARA")))
    yalan = bytearray(veri)
    son = yalan.rfind(b"PK\x05\x06")
    yalan[son + 8 : son + 12] = struct.pack("<HH", 2, 2)  # 3 başlık var, EOCD 2 diyor
    with pytest.raises(Taranamadi, match="çelişiyor"):
        list(arsiv.tldr_sayfalari(bytes(yalan)))


def test_zipfile_baska_sayi_okursa_reddedilir(monkeypatch):
    """Çift denetim: ayrıştırıcılar ayrışırsa (burada sahte sayıyla) ZipFile'ın üye sayısı
    bizimkiyle eşit değil: ret."""
    veri = _zip({"pages.en/common/a.md": "> a", "pages.en/common/b.md": "> b"})
    monkeypatch.setattr(arsiv, "uye_sayisi", lambda *_a: 1)
    with pytest.raises(Taranamadi, match="ayrışıyor"):
        list(arsiv.tldr_sayfalari(veri))
