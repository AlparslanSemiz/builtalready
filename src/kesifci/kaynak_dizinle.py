"""Kaynak dizininin dizinlenmesi (`kaynak_kur` koşu sonunda çağırır; I-408): katalogdaki
depolara yıldız, kopya ya da çeviri liste kümeleri (örtüşme kuralı), kişisel yıldız dökümleri
(`kaynak_okur.yildiz_dokumu_mu`), araç başına bağımsız hub sayısı (`arac`), aday sırasının dar
tablosu (`sira`) ve FTS5. Hepsi kurulumda yeniden hesaplanır (kural değişince yerinde)."""

import pathlib
import sqlite3
from collections import Counter, defaultdict

from omurga.kesif import kaynak_okur as ko

# `sira`: araç satırının dar kopyası (araç no, log yıldız × log bağımsız hub): aday sırası geniş
# satırı okumadan bulunur (`kaynak_dizini.ARACLAR`)
DIZIN = """
DROP TABLE IF EXISTS arac; DROP TABLE IF EXISTS sira;
CREATE TABLE arac(id INTEGER PRIMARY KEY, anahtar TEXT UNIQUE, hub_sayisi INT);
INSERT INTO arac(anahtar, hub_sayisi) SELECT s.anahtar, count(DISTINCT CASE WHEN s.hub NOT IN
  (SELECT hub FROM cop_hub) THEN coalesce(k.kume, s.hub) END)
  FROM tam s LEFT JOIN hub_kume k ON k.hub = s.hub WHERE s.adres != s.bolum_adres
  GROUP BY s.anahtar;
CREATE TABLE sira(id INTEGER PRIMARY KEY, arac INT, carpan REAL);
INSERT INTO sira SELECT s.id, a.id, log10(coalesce(s.yildiz, 0) + 10) * log10(a.hub_sayisi + 9)
  FROM tam s JOIN arac a ON a.anahtar = s.anahtar WHERE s.adres != s.bolum_adres;
CREATE VIRTUAL TABLE ara USING fts5(ad, aciklama, bolum_yolu, content='tam', content_rowid='id',
  tokenize='porter unicode61');
INSERT INTO ara(ara) VALUES('rebuild');
INSERT INTO ara(ara) VALUES('optimize');
INSERT OR REPLACE INTO ilerleme SELECT 'satir_sayisi', count(*) FROM satir;
"""
KOPYA_EN_AZ, KOPYA_ORAN = 30, 0.6  # en az araç satırı; küçük listenin ötekinde geçen payı
UYELIK = """
DROP TABLE IF EXISTS temp.ha; DROP TABLE IF EXISTS temp.hb;
CREATE TEMP TABLE ha AS SELECT DISTINCT hub, anahtar FROM tam WHERE adres != bolum_adres;
CREATE TEMP TABLE hb AS SELECT hub, count(*) AS n FROM temp.ha GROUP BY hub;
DELETE FROM temp.ha WHERE hub IN (SELECT hub FROM temp.hb WHERE n < {en_az});
CREATE INDEX temp.ha_anahtar ON ha(anahtar, hub);
"""
CIFTLER = (  # örtüşen liste çiftleri: ortak araç ≥ oran × küçük listenin araç sayısı
    "SELECT x.hub, y.hub FROM temp.ha x JOIN temp.ha y ON y.anahtar = x.anahtar AND x.hub < y.hub "
    "JOIN temp.hb bx ON bx.hub = x.hub JOIN temp.hb bz ON bz.hub = y.hub "
    "GROUP BY x.hub, y.hub HAVING count(*) >= ? * min(bx.n, bz.n)"
)
YILDIZ = """
UPDATE satir SET yildiz = NULL;
CREATE TEMP TABLE kat(anahtar TEXT PRIMARY KEY, yildiz INT);
INSERT OR IGNORE INTO kat SELECT lower(ad), yildiz FROM k.repo;
UPDATE satir SET yildiz = (SELECT yildiz FROM temp.kat WHERE kat.anahtar = satir.depo)
  WHERE depo IS NOT NULL;
"""


def kopya_kumeleri(ciftler: list[tuple[str, str]]) -> dict[str, str]:
    """Örtüşen çiftlerden kopya kümeleri (birleşim-bul): hub → kümenin en küçük adlı üyesi;
    hiçbir çiftte olmayan hub yer almaz."""
    ata: dict[str, str] = {}

    def kok(h: str) -> str:
        while ata.setdefault(h, h) != h:
            h = ata[h]
        return h

    for x, y in ciftler:
        a, c = sorted((kok(x), kok(y)))
        ata[c] = a
    return {h: kok(h) for h in list(ata)}


def kumele(b: sqlite3.Connection) -> int:
    """Kopya ya da çeviri listeleri kurulumda bulur (örtüşme kuralı, elle ad yok): `hub_kume`;
    bağımsız hub sayımında küme tek sayılır. Küme sayısını döner."""
    b.executescript(UYELIK.format(en_az=KOPYA_EN_AZ))
    kumeler = kopya_kumeleri(b.execute(CIFTLER, (KOPYA_ORAN,)).fetchall())
    b.executescript("DROP TABLE IF EXISTS hub_kume; CREATE TABLE hub_kume(hub TEXT PRIMARY KEY,"
                    " kume TEXT); DROP TABLE temp.ha; DROP TABLE temp.hb;")  # fmt: skip
    b.executemany("INSERT INTO hub_kume VALUES (?, ?)", kumeler.items())
    return len(set(kumeler.values()))


def copleri_isle(b: sqlite3.Connection) -> int:
    """Kişisel yıldız dökümlerini (`kaynak_okur.yildiz_dokumu_mu`) `cop_hub`'a yazar: bağımsız hub
    sayımında yer almaz. Sayısını döner."""
    kokler: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for hub, yol, n in b.execute(
        "SELECT b.hub, b.yol, count(*) FROM satir s JOIN bolum b ON b.id = s.bolum "
        "WHERE s.adres != b.adres GROUP BY b.id"
    ):
        kokler[hub][(yol or "").split(" › ")[0]] += n
    cop = [(h,) for h, k in kokler.items() if ko.yildiz_dokumu_mu(h, k)]
    b.executescript("DROP TABLE IF EXISTS cop_hub; CREATE TABLE cop_hub(hub TEXT PRIMARY KEY);")
    b.executemany("INSERT INTO cop_hub VALUES (?)", cop)
    return len(cop)


def dizinle(b: sqlite3.Connection, katalog: pathlib.Path) -> str:
    """Yıldız (katalog varsa), kopya kümeleri, bağımsız hub sayısı ve FTS5; özet döner."""
    if katalog.is_file():
        b.execute("ATTACH DATABASE ? AS k", (f"{katalog.resolve().as_uri()}?mode=ro",))
        b.executescript(YILDIZ)
    b.create_function("anahtar_", 1, ko.anahtar, deterministic=True)  # kural değişince yerinde
    b.execute("UPDATE satir SET anahtar = anahtar_(adres)")
    kume, cop = kumele(b), copleri_isle(b)
    b.executescript(DIZIN)
    b.commit()
    satir, hub, arac, katalogda, disi = b.execute(
        "SELECT count(*), (SELECT count(*) FROM hub), (SELECT count(*) FROM arac), "
        "count(DISTINCT depo) FILTER (WHERE yildiz IS NOT NULL), "
        "count(DISTINCT depo) FILTER (WHERE depo IS NOT NULL AND yildiz IS NULL) FROM satir"
    ).fetchone()
    return (f"{satir} satır, {hub} hub ({kume} kopya kümesi, {cop} yıldız dökümü), {arac} araç; "
            f"katalogdaki depo "
            f"{katalogda}, katalog dışı depo {disi}")  # fmt: skip
