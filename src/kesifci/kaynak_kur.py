"""Kaynak dizinini (`kaynak_dizini`) üretir ve tazeler (I-408). Tek komut, sürdürülebilir:
`uv run python -m omurga kaynak-kur [--hub AD ...] [--istek 1500] [--yigin 280] [--tazele]`.
Hub kaydı `hublar.toml`; yalnız `durum = "alindi"` olanlar okunur (`kaynak_indir`; Stack Exchange
`yigin_dokum`). Kurulum kopya dosyada (`<dizin>.kur`) yapılır, bitince yerine konur (rename):
ürün kurulum boyunca eski dizini okur; Ctrl-C, beklenmeyen hata ya da disk dolması eldeki dizini
bozmaz. Her parça indirilince kopyaya yazılır ve commit edilir; yarıda kalan koşu (429, istek
bütçesi, ağ hatası, Ctrl-C) aynı komutla kopyadan, kaldığı yerden sürer. Artımlı: bitmiş parça
yalnız deposu indirildiği günden sonra itildiyse yeniden çekilir (`Parca.itme`; haftalık tarama
bu komutu koşar); `--tazele` seçilen hub'ların bütün parçalarını yeniden çeker (satırlar parça
parça yerinde değişir). Koşu sonunda dizin kurulur: katalogdaki depolara yıldız (yoksa "katalogda
yok"), araç başına bağımsız hub sayısı, FTS5. Son dosya `BOYUT_AZAMI`'yı geçecekse indirme durur,
geçtiyse yerine konmaz. İndirilen her şey güvenilmeyen veridir: yalnız ayrıştırılır
(`kaynak_okur`)."""

import argparse
import contextlib
import json
import pathlib
import shutil
import sqlite3
import sys

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_indir as ki
from omurga.kesif import kaynak_okur as ko
from omurga.kesif import yigin_dokum as yd
from omurga.kesif._dis import Taranamadi, toml_oku
from omurga.kesif.katalog import katalog_yolu

KAYIT = pathlib.Path(__file__).with_name("hublar.toml")
ISTEK, BOYUT_AZAMI = 1500, 450 << 20  # awesome.ecosyste.ms isteği (koşu başına), son dosya baytı
KOPYA_PAYI = 64 << 20  # kopyanın büyümesi ve FTS'nin yeniden kurulması için ek boş yer (bayt)
TAHMIN = 1.5  # son dosya / dizinlenmemiş satırlar (16.12 dizini: FTS, arac ve sira ≈ %50 ekler)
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


def kopya_yolu(hedef: pathlib.Path) -> pathlib.Path:
    """Kurulumun yapıldığı kopya: `<dizin>.kur` (yarıda kalırsa sonraki koşu bundan sürer)."""
    return hedef.with_name(hedef.name + ".kur")


def kopya_hazirla(hedef: pathlib.Path) -> pathlib.Path:
    """Kopyayı hazırlar: yarım kopya varsa odur (sürdürme), yoksa dizinin kopyası (geçici adla
    yazılıp yerine konur: yarım kopya kalmaz). Boş yer kopyaya (`KOPYA_PAYI` ile) yetmezse
    başlamadan `SystemExit`; bağ ya da olağan dışı dosyaya yazılmaz."""
    kopya = kopya_yolu(hedef)
    for yol in (hedef, kopya):
        if yol.is_symlink() or (yol.exists() and not yol.is_file()):
            raise SystemExit(f"dizin dosyası olağan dosya değil ({yol}); elle bak")
    hedef.parent.mkdir(parents=True, exist_ok=True)
    kopyalanacak = hedef.is_file() and not kopya.exists()
    gerek = KOPYA_PAYI + (hedef.stat().st_size if kopyalanacak else 0)
    if (bos := shutil.disk_usage(hedef.parent).free) < gerek:
        raise SystemExit(f"diskte {bos >> 20} MB boş, kurulum ≈ {gerek >> 20} MB ister "
                         f"({hedef.parent}); yer aç ya da --cikis ile başka diske kur")  # fmt: skip
    if kopyalanacak:
        gecici = hedef.with_name(hedef.name + ".kur.yaziliyor")
        try:
            shutil.copyfile(hedef, gecici)
            gecici.replace(kopya)
        finally:
            gecici.unlink(missing_ok=True)
    return kopya


def ac(yol: pathlib.Path) -> sqlite3.Connection:
    """Kopya dosyasını yazmaya açar (bağ ya da olağan dışı dosyaysa ret); dizinleme tabloları
    (FTS, `arac`, `sira`, kopya kümeleri) düşer: koşu sonunda yeniden kurulur, boyut tahmini doğru
    olur."""
    if yol.is_symlink() or (yol.exists() and not yol.is_file()):
        raise SystemExit(f"dizin dosyası olağan dosya değil ({yol}); elle bak")
    yol.parent.mkdir(parents=True, exist_ok=True)
    b = sqlite3.connect(yol.resolve().as_uri(), uri=True)
    b.executescript(kd.SEMA + "DROP TABLE IF EXISTS ara; DROP TABLE IF EXISTS arac; "
                    "DROP TABLE IF EXISTS sira; DROP TABLE IF EXISTS hub_kume;")  # fmt: skip
    return b


def boyut_denetle(b: sqlite3.Connection) -> None:
    """Dolu sayfalardan tahmin edilen son dosya (`TAHMIN`: dizinleme ekler) `BOYUT_AZAMI`'yı
    geçecekse `ki.Durdu` (tazelemede boşalan sayfa yeniden kullanılır, sayılmaz)."""
    sayfa, bos, boy = (b.execute(f"PRAGMA {p}").fetchone()[0] for p in (
        "page_count", "freelist_count", "page_size"))  # fmt: skip
    if (sayfa - bos) * boy * TAHMIN > BOYUT_AZAMI:
        raise ki.Durdu(f"dizin dosyası {BOYUT_AZAMI >> 20} MB'ı geçecek")


def yerine_koy(kopya: pathlib.Path, hedef: pathlib.Path) -> str:
    """Kurulan kopya dizinin yerine (`os.replace`: okuyan süreç eski dosyayı okumayı sürdürür);
    `BOYUT_AZAMI`'yı geçtiyse konmaz, not döner."""
    if (boyut := kopya.stat().st_size) > BOYUT_AZAMI:
        return (
            f"dizin {boyut >> 20} MB, sınır {BOYUT_AZAMI >> 20} MB: yerine konmadı, eski dizin "
            f"kullanılıyor ({kopya} duruyor; hub seçimini daralt ya da sınırı gözden geçir)"
        )
    kopya.replace(hedef)
    return ""


def guncel(p: ki.Parca, indirilen: str | None) -> bool:
    """Parça bitmiş ve deposu indirildiği günden önce mi itildi (itme tarihi bilinmiyorsa bitmiş
    parça güncel sayılır)."""
    return indirilen is not None and not (p.itme and p.itme[:10] >= indirilen)


def topla(b: sqlite3.Connection, hub: dict, butce: ki.Butce, tazele: bool = False) -> list[str]:
    """Hub'ın güncel olmayan (`guncel`; `tazele` ile bütün) parçalarını indirir ve yazar; alınamayan
    parça atlanır ve döner. Parça listesi alınınca listede olmayan eski parça silinir
    (`bayat_sil`: seçimden düşen liste, aileden çıkan ya da silinen dosya). Bütçe, 429 ya da boyut
    sınırında `ki.Durdu`."""
    atlanan, bitti = [], dict(b.execute("SELECT parca, tarih FROM bitti").fetchall())
    parcalar = ki.parcalar(hub, butce)
    if silinen := bayat_sil(b, [hub["ad"]], {p.anahtar for p in parcalar}):
        atlanan.append(
            f"{hub['ad']}: bayat {silinen} parça silindi (seçimden ya da kaynaktan düştü)"
        )
    for p in parcalar:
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


def bayat_sil(b: sqlite3.Connection, kayitlar: list[str], kalan: set[str] | None = None) -> int:
    """`kayitlar`daki (hub kaydı adı) hub'ların `kalan` dışındaki parçaları silinir (`kalan` yoksa
    hepsi: kayıttan çıkan ya da elenen hub); silinen parça sayısı. Commit edilir."""
    parcalar = {p for (p,) in b.execute(
        "SELECT DISTINCT b.parca FROM bolum b JOIN hub h ON h.ad = b.hub "
        "WHERE h.kayit IN (SELECT value FROM json_each(?))", (json.dumps(kayitlar),))}  # fmt: skip
    silinen = sorted(parcalar - (kalan or set()))
    for parca in silinen:
        kd.parca_sil(b, parca)
    b.execute("DELETE FROM hub WHERE kayit IN (SELECT value FROM json_each(?)) "
              "AND ad NOT IN (SELECT hub FROM bolum)", (json.dumps(kayitlar),))  # fmt: skip
    b.commit()
    return len(silinen)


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
    """Kopyada indirir (sürdürülebilir), dizinler ve yerine koyar; özet döner. Hub'ın durması
    (bütçe, 429, ağ) not olur, dizin yine kurulur; Ctrl-C ve beklenmeyen hata kopyayı bırakır
    (eldeki dizin aynı, sonraki koşu sürdürür)."""
    secilen = hublar(arg.hub)
    kopya = kopya_hazirla(arg.cikis)
    with contextlib.closing(ac(kopya)) as b:
        butce, notlar = ki.Butce(arg.istek), []
        for hub in secilen:
            notlar += _hub_topla(b, hub, butce, arg)
        alinan = {h["ad"] for h in hublar()}  # kayıttan çıkan ya da elenen hub'ın satırı kalmaz
        kayitsiz = [k for (k,) in b.execute("SELECT DISTINCT kayit FROM hub") if k not in alinan]
        if silinen := bayat_sil(b, kayitsiz):
            notlar.append(f"kayıtta olmayan hub: bayat {silinen} parça silindi")
        ozet = dizinle(b, arg.katalog)
    if yerlesmedi := yerine_koy(kopya, arg.cikis):
        notlar.append(yerlesmedi)
    boyut = arg.cikis.stat().st_size >> 20 if arg.cikis.is_file() else 0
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
    try:
        print(kur(ayr.parse_args(argv)))
    except KeyboardInterrupt:
        sys.exit("kaynak-kur: kesildi; eldeki dizin aynı, aynı komut kopyadan kaldığı yerden sürer")
    print(
        "Lisanslar hub başına hublar.toml'da; dizin yalnız bu makinede, dağıtılmaz.",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
