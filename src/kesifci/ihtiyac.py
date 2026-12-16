"""İhtiyaç metni kaynağı: başka ellerin yazdığı tarifler (kaynak dizininin madde ve bölümleri,
tldr-pages tanım ve örnek cümleleri, Debian uzun paket açıklamaları) yerel SQLite FTS5 dosyasında,
katalog adaylarıyla kaynaştırılır. Model yok, sorgu anında ağ yok. Kaynak başına ayrı liste
(bm25 × log10(yıldız + 10), ilk `DERIN`) ve katalogun kendi listesi RRF (k = 10) ile birleşir; ilk
`KATALOG_AZAMI` aday döner (deney 15.12: tek tabloda birleştirmek uzun belgeye yaslanıyor, ayrı
listeler iyi; `kayit/2026-12-15-kesif-2.md` "6. tur"). Dosya depo dışında: `LONCA_IHTIYAC` ya da
katalogun yanında `ihtiyac.db`; üretimi `omurga/kesif/ihtiyac_kur.py`. Dosya yoksa ya da bozuksa
katalog tek başına koşar ve not düşer (soru ölçülemez olmaz). Salt okur, sorgu parametreli,
terimler tırnaklı FTS5 dizgesi (`katalog.fts_ifadesi`)."""

import contextlib
import os
import pathlib
import sqlite3
from collections.abc import Iterator

from omurga.kesif import kaynaklari as kk
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.katalog import (
    KATALOG_AZAMI,
    SORGU,
    fts_ifadesi,
    katalog_adayi,
    katalog_yolu,
)
from omurga.kesif.katalog import katalog_tara as yalniz_katalog
from omurga.kesif.kurallar import siralama, temel

ATIF = (
    "awesome listeleri ve kaynak dizini (lisans liste başına, hublar.toml; awesome.ecosyste.ms ve "
    "Stack Exchange CC BY-SA 4.0), tldr-pages (CC BY 4.0), Debian paket açıklamaları (paket "
    "lisansları)"
)
KAYNAKLAR = ("awesome", "tldr", "debian")
DERIN = 50  # kaynak başına liste derinliği (katalog listesi de); deneydeki değer
NOT_ANAHTARI = "ihtiyaç-metni/dosya"  # "/": ölçümde taranamadı sayılmaz, tabloda görünür
TARIF = (  # kaynak başına: bm25 × log yıldız (yıldız ağırlığı şart: deney), dil süzgeciyle
    "SELECT m.katalog_id, m.ad FROM tarif JOIN metin m ON m.id = tarif.rowid "
    "WHERE tarif MATCH ? AND m.kaynak = ? AND (? IS NULL OR lower(m.dil) = ?) "
    "ORDER BY bm25(tarif) * log10(m.yildiz + 10) LIMIT ?"
)
KATALOG_SATIRI = SORGU.partition(" FROM ")[0] + " FROM repo r WHERE r.id = ?"  # aynı sütunlar
METINLER = "SELECT kaynak, metin FROM metin WHERE ad = ? ORDER BY kaynak"


def ihtiyac_yolu() -> pathlib.Path:
    """İhtiyaç dosyası: `LONCA_IHTIYAC` ya da katalogun yanında `ihtiyac.db`."""
    if yol := os.environ.get("LONCA_IHTIYAC"):
        return pathlib.Path(yol)
    return katalog_yolu().with_name("ihtiyac.db")


@contextlib.contextmanager
def _baglan(yol: pathlib.Path, katalog: pathlib.Path) -> Iterator[sqlite3.Connection]:
    """İhtiyaç dosyasını salt okur açar, katalogu salt okur ekler (`k`). Biri yoksa ya da bozuksa
    `Uygulanamaz`."""
    for ad, dosya in (("ihtiyaç metni", yol), ("katalog", katalog)):
        if not dosya.is_file():
            raise Uygulanamaz(f"{ad} dosyası bu makinede yok ({dosya})")
    try:
        with contextlib.closing(
            sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True)
        ) as b:
            b.execute("ATTACH DATABASE ? AS k", (f"{katalog.resolve().as_uri()}?mode=ro",))
            yield b
    except sqlite3.Error as hata:
        neden = type(hata).__name__  # SQLite iletisi dosyadaki metni taşıyabilir: yalnız sınıf adı
        raise Uygulanamaz(
            f"ihtiyaç metni bozuk: yeniden üret (python -m omurga ihtiyac-kur; {neden})"
        ) from hata


def _listeler(b: sqlite3.Connection, ifade: str, dil: str | None) -> tuple[dict, list[list[str]]]:
    """Katalog listesi ve kaynak başına tarif listeleri (küçük harfli adlar); ad → katalog satırı
    ya da katalog kimliği."""
    satirlar: dict[str, tuple | int] = {}
    katalog = [s for s in b.execute(SORGU, (ifade, dil, dil, DERIN)) if isinstance(s[0], str)]
    listeler = [[s[0].lower() for s in katalog]]
    satirlar.update((s[0].lower(), s) for s in katalog)
    for kaynak in KAYNAKLAR:  # yanlış türlü satır (bozuk ya da elle değişmiş dosya) düşer
        bulunan = [
            (k, ad)
            for k, ad in b.execute(TARIF, (ifade, kaynak, dil, dil, DERIN))
            if isinstance(k, int) and isinstance(ad, str)
        ]
        listeler.append([ad.lower() for _, ad in bulunan])
        for kimlik, ad in bulunan:
            satirlar.setdefault(ad.lower(), kimlik)
    return satirlar, listeler


def _aday(b: sqlite3.Connection, satir: tuple | int, sira: int, tarif: list[str]) -> dict | None:
    """Kaynaşık sıradaki aday: katalog satırından (`katalog_adayi`); tarif listesinden geldiyse
    satırı kimlikle okunur. Tarif metni ilgiye katılır, hangi tarif kaynağında bulunduğu `tarif`."""
    kayit = b.execute(KATALOG_SATIRI, (satir,)).fetchone() if isinstance(satir, int) else satir
    aday = katalog_adayi(kayit, sira) if kayit else None
    if aday and tarif:
        metinler = b.execute(METINLER, (aday["ad"],)).fetchall()
        ek = " ".join(
            m[: temel.ACIKLAMA_AZAMI] for k, m in metinler if k in tarif and isinstance(m, str)
        )
        aday |= {"metin": f"{aday['metin']} {ek}".strip(), "tarif": tarif}
    return aday


def ihtiyac_ara(
    kumeler: list[set[str]],
    dil: str | None,
    yol: pathlib.Path | None = None,
    katalog: pathlib.Path | None = None,
) -> list:
    """Katalog + tarif listelerinin RRF'si, ilk `KATALOG_AZAMI` aday. Dosyalardan biri yoksa ya
    da bozuksa `Uygulanamaz`."""
    ifade = fts_ifadesi(kumeler)
    with _baglan(yol or ihtiyac_yolu(), katalog or katalog_yolu()) as b:
        if not ifade:
            return []
        satirlar, listeler = _listeler(b, ifade, dil)
        adaylar = []
        for sira, ad in enumerate(siralama.rrf_sirasi(listeler), 1):
            tarif = [k for k, liste in zip(KAYNAKLAR, listeler[1:], strict=True) if ad in liste]
            if aday := _aday(b, satirlar[ad], sira, tarif):
                adaylar.append(aday)
            if len(adaylar) == KATALOG_AZAMI:
                break
    return adaylar


def katalog_tara(sorgu: str, notlar: dict[str, str]) -> list:
    """`once_var_mi`'nin katalog kaynağı: katalog + ihtiyaç metni. İhtiyaç dosyası yoksa ya da
    bozuksa yalnız katalog; neden `notlar`'a (`NOT_ANAHTARI`). Katalog yoksa `Uygulanamaz`."""
    sozluk = kk.sozluk()
    kumeler, dil = siralama.kumeler(sorgu, sozluk), siralama.terimler(sorgu, sozluk)[1]
    try:
        return ihtiyac_ara(kumeler, dil)
    except Uygulanamaz as hata:
        adaylar = yalniz_katalog(sorgu)  # katalog da yoksa `Uygulanamaz`: not düşmez
        notlar[NOT_ANAHTARI] = f"uygulanamaz, yalnız katalog: {hata}"[:200]
        return adaylar


def tarif_notu(aday: dict) -> list[str]:
    """Kalite notu: aday hangi tarif kaynağında (awesome, tldr, debian) bulundu."""
    return [f"tarif: {', '.join(aday['tarif'])}"] if aday.get("tarif") else []
