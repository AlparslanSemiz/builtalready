"""Arama bütçesi deney kolu (T10 A1; ölçülür, pozitifse ürüne alınır): bir ihtiyacın toplam GitHub
araması tavanı. Açma anahtarı `LONCA_DENEY_ARAMA_BUTCESI` (pozitif tam sayı; yoksa kapalı ve
davranış eskisi gibi: sorgu başına `VARSAYILAN` varyant, model alt sorgusu da tam hat). Açıkken
cümlede model alt sorgularının her biri `paylar` kadar varyant, özgün cümle kalanını alır (özgün
tarama model cevabından önce başladığından alt sorgu sayısı en çok `ALT_AZAMI` sayılır); kısa
sorgu tek başına bütçeyi aşmaz. Varyant listesinin sonu düşer (öncelik `varyantlar`'ın sırası;
türe göre düşürme ölçümde kazanç vermedi, kısa sorguda README varyantının tek bulduğunu
kaybettirdi). Ölçüm (T10): özgün cümlenin kendi GitHub varyantları havuza neredeyse hiç isabet
katmıyor, alt sorguların ilk varyantları taşıyor; bu yüzden pay alt sorgulara eşit dağılır.
Yapılan ve bütçeden ya da süreden atlanan aramalar koşu boyunca `kayit`'ta toplanır (tabloya
ve JSON'a sayı olarak girer)."""

import contextlib
import os
import threading
from collections.abc import Iterator, Sequence

from omurga.kesif.kurallar import siralama

VARSAYILAN, ALT_AZAMI = 8, 3  # özgün varyant tavanı; model en çok 3 sorgu verir (şema)
ANAHTAR, TEK_ZENGIN = "LONCA_DENEY_ARAMA_BUTCESI", "LONCA_DENEY_TEK_ZENGIN"
Varyant = tuple[str, str | None]
ALT: dict[str, int] = {}  # model alt sorgusu metni → varyant payı (genişletme süresince)
KAYIT: dict[str, list[str] | None] = {"kullanilan": None, "atlanan": None}
KILIT = threading.Lock()


def butce() -> int | None:
    """Açıksa toplam arama tavanı; kapalıysa (ya da biçim dışıysa) None."""
    deger = os.environ.get(ANAHTAR, "").strip()
    return int(deger) if deger.isdigit() and int(deger) > 0 else None


def paylar(toplam: int) -> tuple[int, int]:
    """(özgün cümlenin, her model alt sorgusunun) varyant payı: bütçe özgün cümle ve en çok
    `ALT_AZAMI` alt sorgu arasında eşit bölünür, artan özgüne (en az 1, en çok `VARSAYILAN`)."""
    alt = max(1, toplam // (ALT_AZAMI + 1))
    return max(1, min(VARSAYILAN, toplam - ALT_AZAMI * alt)), alt


def varyant_payi(sorgu: str, terim_sayisi: int) -> int:
    """Sorgunun GitHub varyant tavanı: kapalıyken `VARSAYILAN`; açıkken alt sorguysa payı, uzun
    cümleyse özgün payı, kısa sorguysa bütçe (en çok `VARSAYILAN`)."""
    if (toplam := butce()) is None:
        return VARSAYILAN
    if sorgu in ALT:
        return ALT[sorgu]
    if terim_sayisi > siralama.UZUN:
        return paylar(toplam)[0]
    return min(VARSAYILAN, toplam)


def hafif(sorgu: str) -> bool:
    """Tek zenginleştirme deneyi (A1b, `LONCA_DENEY_TEK_ZENGIN=1`) açık ve sorgu model alt
    sorgusuysa True: alt sorgu yalnız aday toplar; README, komşu ve ecosyste.ms birleşimde."""
    return tek_zengin() and sorgu in ALT


def tek_zengin() -> bool:
    """Tek zenginleştirme deneyi (A1b) açık mı."""
    return os.environ.get(TEK_ZENGIN) == "1"


def sec(varyantlar: Sequence[Varyant], pay: int) -> tuple[list[Varyant], list[Varyant]]:
    """(aranacak, bütçeden atlanan): listenin ilk `pay` varyantı aranır, kalanı atlanır."""
    return list(varyantlar[:pay]), list(varyantlar[pay:])


@contextlib.contextmanager
def alt_sorgular(sorgular: Sequence[str]) -> Iterator[None]:
    """Blok boyunca model alt sorguları tanımlı: payı (bütçe kapalıyken `VARSAYILAN`) ve
    tek zenginleştirme deneyinde hafif tarama (`hafif`)."""
    toplam = butce()
    pay = {q: paylar(toplam)[1] if toplam else VARSAYILAN for q in sorgular}
    with KILIT:
        ALT.update(pay)
    try:
        yield
    finally:
        with KILIT:
            for q in pay:
                ALT.pop(q, None)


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
