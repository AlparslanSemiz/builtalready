"""Kaynak dizinini (`kaynak_dizini`) üretir ve tazeler (I-408). Tek komut, sürdürülebilir:
`uv run python -m omurga kaynak-kur [--hub AD ...] [--istek 1500] [--yigin 280] [--tazele]`.
Hub kaydı `hublar.toml`; yalnız `durum = "alindi"` olanlar okunur (`kaynak_indir`; Stack Exchange
`yigin_dokum`). Her parça indirilince yazılır ve commit edilir; yarıda kalan koşu (429, istek
bütçesi, ağ hatası, Ctrl-C) aynı komutla kaldığı yerden sürer. Artımlı: bitmiş parça yalnız
deposu indirildiği günden sonra itildiyse yeniden çekilir (`Parca.itme`; haftalık tarama bu
komutu koşar); `--tazele` seçilen hub'ların bütün parçalarını yeniden çeker (satırlar parça parça
yerinde değişir). Koşu sonunda dizin kurulur:
katalogdaki depolara yıldız (yoksa "katalogda yok"), araç başına bağımsız hub sayısı, FTS5.
Dosya `BOYUT_AZAMI`'yı geçince indirme durur. İndirilen her şey güvenilmeyen veridir: yalnız
ayrıştırılır (`kaynak_okur`)."""

import argparse
import contextlib
import pathlib
import sqlite3
import sys

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_indir as ki
from omurga.kesif import kaynak_okur as ko
from omurga.kesif import yigin_dokum as yd
from omurga.kesif._dis import Taranamadi, toml_oku
from omurga.kesif.katalog import katalog_yolu

KAYIT = pathlib.Path(__file__).with_name("hublar.toml")
ISTEK, BOYUT_AZAMI = 1500, 450 << 20  # awesome.ecosyste.ms isteği (koşu başına), dosya baytı
# `sira`: araç satırının dar kopyası (araç no, log yıldız × log bağımsız hub): aday sırası geniş
# satırı okumadan bulunur (`kaynak_dizini.ARACLAR`)
DIZIN = """
DROP TABLE IF EXISTS arac; DROP TABLE IF EXISTS sira;
CREATE TABLE arac(id INTEGER PRIMARY KEY, anahtar TEXT UNIQUE, hub_sayisi INT);
INSERT INTO arac(anahtar, hub_sayisi) SELECT s.anahtar, count(DISTINCT coalesce(k.kume, s.hub))
  FROM tam s LEFT JOIN hub_kume k ON k.hub = s.hub WHERE s.adres != s.bolum_adres
  GROUP BY s.anahtar;
CREATE TABLE sira(id INTEGER PRIMARY KEY, arac INT, carpan REAL);
INSERT INTO sira SELECT s.id, a.id, log10(coalesce(s.yildiz, 0) + 10) * log10(a.hub_sayisi + 9)
  FROM tam s JOIN arac a ON a.anahtar = s.anahtar WHERE s.adres != s.bolum_adres;
CREATE VIRTUAL TABLE ara USING fts5(ad, aciklama, bolum_yolu, content='tam', content_rowid='id',
  tokenize='porter unicode61');
INSERT INTO ara(ara) VALUES('rebuild');
INSERT INTO ara(ara) VALUES('optimize');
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


def hublar(secilen: list[str] | None = None, kayit: pathlib.Path = KAYIT) -> list[dict]:
    """Alınan hub kayıtları; `secilen` verilirse yalnız onlar (bilinmeyen ad `SystemExit`)."""
    hepsi = [h for h in toml_oku(kayit)["hub"] if h["durum"] == "alindi"]
    if bilinmeyen := set(secilen or []) - {h["ad"] for h in hepsi}:
        raise SystemExit(f"hublar.toml'da alınan böyle hub yok: {', '.join(sorted(bilinmeyen))}")
    return [h for h in hepsi if not secilen or h["ad"] in secilen]


def ac(yol: pathlib.Path) -> sqlite3.Connection:
    """Dizin dosyasını yazmaya açar (bağ ya da olağan dışı dosyaysa ret); FTS düşer: yazarken
    bayatlamasın, sorgu bu arada "kuruluyor" der."""
    if yol.is_symlink() or (yol.exists() and not yol.is_file()):
        raise SystemExit(f"dizin dosyası olağan dosya değil ({yol}); elle bak")
    yol.parent.mkdir(parents=True, exist_ok=True)
    b = sqlite3.connect(yol.resolve().as_uri(), uri=True)
    b.executescript(kd.SEMA + "DROP TABLE IF EXISTS ara;")
    return b


def boyut_denetle(b: sqlite3.Connection) -> None:
    """Dosyanın dolu sayfaları `BOYUT_AZAMI`'yı geçtiyse `ki.Durdu` (disk payı; tazelemede boşalan
    sayfa yeniden kullanılır, sayılmaz)."""
    sayfa, bos, boy = (b.execute(f"PRAGMA {p}").fetchone()[0] for p in (
        "page_count", "freelist_count", "page_size"))  # fmt: skip
    if (sayfa - bos) * boy > BOYUT_AZAMI:
        raise ki.Durdu(f"dizin dosyası {BOYUT_AZAMI >> 20} MB'ı geçti")


def guncel(p: ki.Parca, indirilen: str | None) -> bool:
    """Parça bitmiş ve deposu indirildiği günden önce mi itildi (itme tarihi bilinmiyorsa bitmiş
    parça güncel sayılır)."""
    return indirilen is not None and not (p.itme and p.itme[:10] >= indirilen)


def topla(b: sqlite3.Connection, hub: dict, butce: ki.Butce, tazele: bool = False) -> list[str]:
    """Hub'ın güncel olmayan (`guncel`; `tazele` ile bütün) parçalarını indirir ve yazar; alınamayan
    parça atlanır ve döner. Bütçe, 429 ya da boyut sınırında `ki.Durdu`."""
    atlanan, bitti = [], dict(b.execute("SELECT parca, tarih FROM bitti").fetchall())
    for p in ki.parcalar(hub, butce):
        if not tazele and guncel(p, bitti.get(p.anahtar)):
            continue
        boyut_denetle(b)
        try:
            satirlar = p.oku()
        except Taranamadi as hata:
            atlanan.append(f"{p.anahtar}: {str(hata)[:60]}")
            continue
        kd.yaz(b, p.anahtar, kd.Hub(p.hub, p.adres, hub["ad"], hub["lisans"]), satirlar)
        b.commit()
    return atlanan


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


def dizinle(b: sqlite3.Connection, katalog: pathlib.Path) -> str:
    """Yıldız (katalog varsa), kopya kümeleri, bağımsız hub sayısı ve FTS5; özet döner."""
    if katalog.is_file():
        b.execute("ATTACH DATABASE ? AS k", (f"{katalog.resolve().as_uri()}?mode=ro",))
        b.executescript(YILDIZ)
    b.create_function("anahtar_", 1, ko.anahtar, deterministic=True)  # kural değişince yerinde
    b.execute("UPDATE satir SET anahtar = anahtar_(adres)")
    kume = kumele(b)
    b.executescript(DIZIN)
    b.commit()
    satir, hub, arac, katalogda, disi = b.execute(
        "SELECT count(*), (SELECT count(*) FROM hub), (SELECT count(*) FROM arac), "
        "count(DISTINCT depo) FILTER (WHERE yildiz IS NOT NULL), "
        "count(DISTINCT depo) FILTER (WHERE depo IS NOT NULL AND yildiz IS NULL) FROM satir"
    ).fetchone()
    return (f"{satir} satır, {hub} hub ({kume} kopya kümesi), {arac} araç; katalogdaki depo "
            f"{katalogda}, katalog dışı depo {disi}")  # fmt: skip


def _hub_topla(
    b: sqlite3.Connection, hub: dict, butce: ki.Butce, arg: argparse.Namespace
) -> list[str]:
    """Tek hub; durması (bütçe, 429, ağ) öteki hub'ları durdurmaz, notu döner."""
    try:
        if hub["bicim"] == "yigin":
            boyut_denetle(b)  # koşu başına en çok ≈ 280 sayfa eklenir
            yigin_hub = kd.Hub(yd.HUB, hub["adres"], hub["ad"], hub["lisans"])
            return [yd.indir(b, arg.yigin, yigin_hub)]
        return topla(b, hub, butce, arg.tazele)
    except (ki.Durdu, Taranamadi) as hata:
        return [
            f"{hub['ad']}: durdu ({type(hata).__name__}: {str(hata)[:80]}); aynı komutla sürdür"
        ]


def kur(arg: argparse.Namespace) -> str:
    """İndirir (sürdürülebilir) ve dizinler; özet döner. Durdurulsa da dizin kurulur."""
    secilen = hublar(arg.hub)
    with contextlib.closing(ac(arg.cikis)) as b:
        butce, notlar = ki.Butce(arg.istek), []
        try:
            for hub in secilen:
                notlar += _hub_topla(b, hub, butce, arg)
        except KeyboardInterrupt:
            notlar.append("kesildi; aynı komutla sürdür")
        finally:
            ozet = dizinle(b, arg.katalog)
    boyut = arg.cikis.stat().st_size >> 20
    return "\n".join([*notlar, f"{arg.cikis}: {ozet}; {butce.sayac} awesome isteği; {boyut} MB"])


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: indir (sürdürülebilir), dizinle; atıf notu basılır."""
    ayr = argparse.ArgumentParser(prog="omurga kaynak-kur", description="Kaynak dizinini kurar.")
    ayr.add_argument("--hub", action="append", help="yalnız bu hub (tekrarlanabilir)")
    ayr.add_argument("--istek", type=int, default=ISTEK, help="awesome.ecosyste.ms istek sınırı")
    ayr.add_argument("--yigin", type=int, default=yd.GUNLUK_AZAMI, help="Stack Exchange isteği")
    ayr.add_argument("--tazele", action="store_true", help="seçilen hub'ları baştan indir")
    ayr.add_argument("--cikis", type=pathlib.Path, default=kd.dizin_yolu())
    ayr.add_argument("--katalog", type=pathlib.Path, default=katalog_yolu())
    print(kur(ayr.parse_args(argv)))
    print(
        "Lisanslar hub başına hublar.toml'da; dizin yalnız bu makinede, dağıtılmaz.",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
