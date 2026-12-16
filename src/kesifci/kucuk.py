"""Küçük araç kanalı (deney t12, 16.12): katalog sırası bm25 × log yıldızdır; 50-199 yıldızlı doğru
araç büyük ama daha az ilgili depoların altında kalır (az bilinen doğrulama setinde katalog ilk 10:
D katmanı 2/40 satır; yıldızsız bm25 ile 11/40). Kanalın iki yıldızsız listesi var: ana katalog
(`YILDIZSIZ`) ve varsa taze katalog (`katalog.taze_yolu`; donmuş katalogda olmayan, 10+ yıldızlı
depolar). Liste başına ilk `KOTA` yeni aday son sıralamada ilk `ILK`'in son yerlerine girer
(`yuvala`): ilk 3 ve üst sıra değişmez, yalnız alt sıralar aşağı kayar. Kota ölçüldü (katalog 3,
taze 1; 2-4 yuva denendi). Dosya yoksa o liste boş; kanal soruyu ölçülemez yapmaz. Ağ yok."""

import pathlib

from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.temel import Aday

KOTA, ILK = (3, 1), 10  # liste başına yuva (ana katalog, taze katalog) ve ölçülen pencere
ETIKET = "küçük-araç"


def _liste(sorgu: str, yol: pathlib.Path | None) -> list[Aday]:
    """Tek dosyada yıldızsız arama; dosya yoksa ya da bozuksa boş (kanal ek kaynaktır)."""
    sozluk = kk.sozluk()
    dil = siralama.terimler(sorgu, sozluk)[1]
    try:
        return kc.katalog_ara(siralama.kumeler(sorgu, sozluk), dil, yol, kc.YILDIZSIZ)
    except Uygulanamaz:
        return []


def tara(sorgu: str) -> list[list[Aday]]:
    """Kanalın listeleri, `KOTA` sırasıyla: ana katalog, taze katalog."""
    return [_liste(sorgu, None), _liste(sorgu, kc.taze_yolu())]


def yuvala(sirali: list[Aday], listeler: list[list[Aday]]) -> list[Aday]:
    """Her listenin ilk `ILK`'te olmayan ilk `KOTA` adayı ilk `ILK`'in son yerlerine (aşağıda
    zaten varsa oradaki zengin satır taşınır; yoksa ölçüleri katalogdaki bayat değerle dolar);
    kaynağına `ETIKET` eklenir."""
    ust = {a["ad"].lower() for a in sirali[:ILK]}
    alt = {a["ad"].lower(): a for a in sirali[ILK:]}
    yeni: dict[str, Aday] = {}
    for liste, kota in zip(listeler, KOTA, strict=True):
        secilen = [a for a in liste if a["ad"].lower() not in ust | yeni.keys()][:kota]
        yeni |= {a["ad"].lower(): alt.get(a["ad"].lower(), a) for a in secilen}
    kc.katalogdan_doldur({k: a for k, a in yeni.items() if k not in alt}, ())
    for a in yeni.values():
        a["kaynak"] = [*a["kaynak"], ETIKET]
    kalan = [a for a in sirali if a["ad"].lower() not in yeni]
    yer = min(len(kalan), ILK - len(yeni))
    return kalan[:yer] + list(yeni.values()) + kalan[yer:]
