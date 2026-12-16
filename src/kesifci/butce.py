"""Arama bütçesi (T10 A1 ve A1b ölçüldü: ilk 10 değişmedi, GitHub çağrısı yarıya indi; 16.12'den
beri varsayılan): bir ihtiyacın toplam GitHub araması tavanı `BUTCE`. Cümlede model alt
sorgularının her biri `paylar` kadar varyant, özgün cümle kalanını alır (özgün tarama model
cevabından önce başladığından alt sorgu sayısı en çok `ALT_AZAMI` sayılır); kısa sorgu tek başına
bütçeyi aşmaz. Model alt sorgusu yalnız aday toplar (`hafif`: README, komşu ve ecosyste.ms
birleşimde bir kez). Varyant listesinin sonu düşer (öncelik `varyantlar`'ın sırası;
türe göre düşürme ölçümde kazanç vermedi, kısa sorguda README varyantının tek bulduğunu
kaybettirdi). Ölçüm (T10): özgün cümlenin kendi GitHub varyantları havuza neredeyse hiç isabet
katmıyor, alt sorguların ilk varyantları taşıyor; bu yüzden pay alt sorgulara eşit dağılır.
Yapılan ve bütçeden ya da süreden atlanan aramalar koşu boyunca `kayit`'ta toplanır (tabloya
ve JSON'a sayı olarak girer)."""

import contextlib
import threading
from collections.abc import Iterator, Sequence

from omurga.kesif.kurallar import siralama

VARSAYILAN, ALT_AZAMI = 8, 3  # özgün varyant tavanı; model en çok 3 sorgu verir (şema)
BUTCE = 8  # bir ihtiyacın GitHub araması tavanı (T10: 19 aramada ilk 10 29/45, 8'de 30/45)
Varyant = tuple[str, str | None]
MODELLI: set[str] = set()  # modelle birlikte koşan özgün sorgu (payı cümleninki gibi)
ALT: dict[str, int] = {}  # model alt sorgusu metni → varyant payı (genişletme süresince)
KAYIT: dict[str, list[str] | None] = {"kullanilan": None, "atlanan": None}
KILIT = threading.Lock()


def paylar(toplam: int) -> tuple[int, int]:
    """(özgün cümlenin, her model alt sorgusunun) varyant payı: bütçe özgün cümle ve en çok
    `ALT_AZAMI` alt sorgu arasında eşit bölünür, artan özgüne (en az 1, en çok `VARSAYILAN`)."""
    alt = max(1, toplam // (ALT_AZAMI + 1))
    return max(1, min(VARSAYILAN, toplam - ALT_AZAMI * alt)), alt


def varyant_payi(sorgu: str, terim_sayisi: int) -> int:
    """Sorgunun GitHub varyant tavanı: alt sorguysa payı, uzun cümleyse ya da modelle birlikte
    koşuyorsa (`MODELLI`) özgün payı, modelsiz kısa sorguysa bütçe (en çok `VARSAYILAN`)."""
    if sorgu in ALT:
        return ALT[sorgu]
    if terim_sayisi > siralama.UZUN or sorgu in MODELLI:
        return paylar(BUTCE)[0]
    return min(VARSAYILAN, BUTCE)


def hafif(sorgu: str) -> bool:
    """Sorgu model alt sorgusuysa True: alt sorgu yalnız aday toplar; README, komşu ve
    ecosyste.ms birleşimde (A1b)."""
    return sorgu in ALT


def sec(varyantlar: Sequence[Varyant], pay: int) -> tuple[list[Varyant], list[Varyant]]:
    """(aranacak, bütçeden atlanan): listenin ilk `pay` varyantı aranır, kalanı atlanır."""
    return list(varyantlar[:pay]), list(varyantlar[pay:])


@contextlib.contextmanager
def alt_sorgular(sorgular: Sequence[str]) -> Iterator[None]:
    """Blok boyunca model alt sorguları tanımlı: payı ve hafif tarama (`hafif`)."""
    pay = dict.fromkeys(sorgular, paylar(BUTCE)[1])
    with KILIT:
        ALT.update(pay)
    try:
        yield
    finally:
        with KILIT:
            for q in pay:
                ALT.pop(q, None)


@contextlib.contextmanager
def modelli(sorgu: str) -> Iterator[None]:
    """Blok boyunca özgün sorgu model alt sorgularıyla koşuyor: bütçeyi onlarla paylaşır."""
    with KILIT:
        MODELLI.add(sorgu)
    try:
        yield
    finally:
        with KILIT:
            MODELLI.discard(sorgu)


@contextlib.contextmanager
def kayit() -> Iterator[dict[str, list[str]]]:
    """Blok boyunca yapılan ve atlanan GitHub aramaları (iç içe açılırsa dıştaki sürer)."""
    onceki = dict(KAYIT)
    if KAYIT["kullanilan"] is None:
        KAYIT.update(kullanilan=[], atlanan=[])
    toplanan = {a: liste for a, liste in KAYIT.items() if liste is not None}
    try:
        yield toplanan
    finally:
        KAYIT.update(onceki)


def atlanan_sayisi() -> int:
    """Açık kayıtta bütçe dışı kalan arama sayısı (hüküm satırına; kayıt kapalıysa 0)."""
    return len(KAYIT["atlanan"] or [])


def yaz(alan: str, sorgu: str) -> None:
    """Açık kayda bir arama ekler (`kullanilan` ya da `atlanan: neden`)."""
    with KILIT:
        if (liste := KAYIT[alan]) is not None:
            liste.append(sorgu)


def ozet(toplanan: dict[str, list[str]]) -> str:
    """Tablo satırı: yapılan ve atlanan arama sayısı (atlananın nedenleriyle)."""
    nedenler: dict[str, int] = {}
    for a in toplanan["atlanan"]:
        neden = a.rsplit(" · ", 1)[-1]
        nedenler[neden] = nedenler.get(neden, 0) + 1
    ek = ", ".join(f"{n} {neden}" for neden, n in nedenler.items())
    return f"GitHub araması: {len(toplanan['kullanilan'])} yapıldı" + (
        f", {len(toplanan['atlanan'])} atlandı ({ek})" if ek else ""
    )


def planla(sorgu: str, sozluk: siralama.Sozluk, varyantlar: Sequence[Varyant]) -> list[Varyant]:
    """Bütçeye sığan varyantlar (`sec`); düşenler kayda "bütçe" nedeniyle yazılır."""
    terim_sayisi = len(siralama.terimler(sorgu, sozluk)[0])
    secilen, atlanan = sec(varyantlar, varyant_payi(sorgu, terim_sayisi))
    for q, _ in atlanan:
        yaz("atlanan", f"{q} · bütçe")
    return secilen
