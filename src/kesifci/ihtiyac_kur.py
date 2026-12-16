"""İhtiyaç metni dosyasını üretir (`omurga/kesif/ihtiyac.py` okur). Tek komut; yerel katalog
(`katalog_kur`) ve kaynak dizini (`kaynak_kur`) önceden kurulu olmalı: `uv run python -m omurga
ihtiyac-kur`. Kaynaklar: (1) kaynak dizini (awesome listeleri, best-of, fmhy, CNCF, Stack Exchange;
lisans hub başına `hublar.toml`): her depo satırının adı, açıklaması ve bölüm yolunun basamakları
(`awesome` kaynağı; I-409: aynı derleme bir kez indirilir, ağsız A-B'de sıralamayı bozmadı).
(2) tldr-pages sürüm arşivi (CC BY 4.0), İngilizce sayfalar. (3) Debian sid `Translation-en` ve
`Sources` (açıklama lisansı paketin lisansı); ikisi resmî yollarından (`omurga.ag`; sade istemci
adı, kimlik ya da e-posta yok). İndirilen her şey güvenilmeyen veridir: yalnız ayrıştırılır,
arşiv üyesi diske açılmaz (yol kalıbı ve boyut sınırı), sıkıştırılmış ve açılmış boyut sınırlı.
Yalnız katalogdaki depolar yazılır (ad, yıldız, dil katalogdan); FTS5 geçici dosyaya yazılır,
bitince yerine konur."""

import argparse
import bz2
import contextlib
import lzma
import os
import pathlib
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime

from omurga.kesif import ihtiyac as ki
from omurga.kesif import ihtiyac_arsiv as arsiv
from omurga.kesif import katalog as kc
from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import tarif as kt
from omurga.kesif._dis import Taranamadi, getir_bayt

TLDR = "https://github.com/tldr-pages/tldr/releases/latest/download/tldr.zip"
DEBIAN = "https://deb.debian.org/debian/dists/sid/main"
CEVIRI, KAYNAK = f"{DEBIAN}/i18n/Translation-en.bz2", f"{DEBIAN}/source/Sources.xz"
BASLIK = {"User-Agent": "need-index/1", "Accept": "application/json"}  # tarayıcı UA'sı 402 döner
ARSIV_AZAMI = 64 << 20  # bayt
YARIM = """
CREATE TABLE IF NOT EXISTS ham(depo TEXT, kaynak TEXT, parca TEXT, UNIQUE(depo, kaynak, parca));
"""
DIZIN_SATIRLARI = (
    "SELECT s.depo, s.ad, s.aciklama, b.yol FROM satir s JOIN bolum b ON b.id = s.bolum "
    "WHERE s.depo IS NOT NULL"
)
SEMA = """
CREATE TABLE metin(id INTEGER PRIMARY KEY, katalog_id INT, ad TEXT, kaynak TEXT, metin TEXT,
  yildiz INT, dil TEXT);
CREATE VIRTUAL TABLE tarif USING fts5(metin, content='metin', content_rowid='id',
  tokenize='porter unicode61');
CREATE TABLE meta(anahtar TEXT PRIMARY KEY, deger TEXT);
"""
BIRLESTIR = """
CREATE TEMP TABLE kat(anahtar TEXT PRIMARY KEY, id INT, ad TEXT, yildiz INT, dil TEXT);
INSERT OR IGNORE INTO kat SELECT lower(ad), id, ad, yildiz, dil FROM k.repo;
INSERT INTO metin(katalog_id, ad, kaynak, metin, yildiz, dil)
  SELECT r.id, r.ad, h.kaynak, substr(group_concat(h.parca, char(10) ORDER BY h.parca), 1, 6000),
  r.yildiz, r.dil FROM (
    SELECT depo, kaynak, parca, sum(length(parca) + 1) OVER (PARTITION BY depo, kaynak
      ORDER BY parca ROWS UNBOUNDED PRECEDING) - length(parca) - 1 AS bas FROM y.ham
  ) h JOIN kat r ON r.anahtar = h.depo WHERE h.bas < 6000 GROUP BY h.depo, h.kaynak;
CREATE INDEX metin_ad ON metin(ad);
INSERT INTO tarif(tarif) VALUES('rebuild');
INSERT INTO tarif(tarif) VALUES('optimize');
"""


def dizinden_topla(y: sqlite3.Connection, dizin: pathlib.Path) -> None:
    """Kaynak dizininin GitHub deposu satırlarından `awesome` tarif parçaları: madde adı, açıklama,
    bölüm yolunun her basamağı (parça başına `tarif.PARCA_AZAMI`). Dizin yoksa `SystemExit`."""
    if not dizin.is_file():
        raise SystemExit(f"kaynak dizini yok ({dizin}); önce: python -m omurga kaynak-kur")
    with contextlib.closing(sqlite3.connect(f"{dizin.resolve().as_uri()}?mode=ro", uri=True)) as d:
        y.executemany("INSERT OR IGNORE INTO ham VALUES (?, 'awesome', ?)", (
            (depo, p.strip()[: kt.PARCA_AZAMI])
            for depo, ad, aciklama, yol in d.execute(DIZIN_SATIRLARI)
            for p in (ad, aciklama, *(yol or "").split(" › ")) if p and p.strip()
        ))  # fmt: skip


def debian_topla(y: sqlite3.Connection) -> dict[str, str]:
    """Debian uzun açıklamaları `ham`'a; ikili paket → depo haritası (tldr eşlemesi için) döner."""
    ikili = kt.ikili_depolari(
        arsiv.ac(
            getir_bayt(KAYNAK, BASLIK, ARSIV_AZAMI), lzma.LZMADecompressor(memlimit=arsiv.XZ_BELLEK)
        )
    )
    ceviri = arsiv.ac(getir_bayt(CEVIRI, BASLIK, ARSIV_AZAMI), bz2.BZ2Decompressor())
    tarifler = ((d, "debian", t) for d, t in kt.debian_tarifleri(ceviri, ikili))
    y.executemany("INSERT OR IGNORE INTO ham VALUES (?, ?, ?)", tarifler)
    return ikili


def tldr_topla(y: sqlite3.Connection, adlar: list[dict[str, str]], veri: bytes) -> None:
    """tldr tariflerini `ham`'a yazar (eşleme `tarif.tldr_deposu`)."""
    for komut, metin in arsiv.tldr_sayfalari(veri):
        bag, tarif = kt.tldr_sayfasi(metin)
        if (depo := kt.tldr_deposu(komut, bag, adlar)) and tarif:
            y.execute("INSERT OR IGNORE INTO ham VALUES (?, 'tldr', ?)", (depo, tarif))


def brew_adlari(katalog: pathlib.Path) -> dict[str, str]:
    """Katalogdaki Homebrew anlatımından formül adı → depo (küçük harf); iki depoya düşen düşer."""
    harita: dict[str, str | None] = {}
    with contextlib.closing(
        sqlite3.connect(f"{katalog.resolve().as_uri()}?mode=ro", uri=True)
    ) as k:
        for ad, brew in k.execute(
            "SELECT ad, brew FROM repo WHERE brew IS NOT NULL AND brew != ''"
        ):
            formul, depo = brew.split()[0], ad.lower()
            harita[formul] = depo if harita.get(formul, depo) == depo else None
    return {f: d for f, d in harita.items() if d}


def yaz(cikis: pathlib.Path, yarim: pathlib.Path, katalog: pathlib.Path, meta: dict) -> int:
    """Yarım dosyadaki parçaları katalogla birleştirip FTS5 dosyasına yazar: dışlayıcı yeni geçici
    dosya (aynı dizinde), bitince `Path.replace` (rename: bağ izlenmez; `cikis` bağsa bağın yerine
    geçer, hedefi ezilmez). Yazılan (depo, kaynak) satırı sayısı."""
    tanitici, ad = tempfile.mkstemp(dir=cikis.parent, prefix=f".{cikis.name}.", suffix=".tmp")
    os.close(tanitici)
    gecici = pathlib.Path(ad)
    try:
        with contextlib.closing(sqlite3.connect(gecici.resolve().as_uri(), uri=True)) as s:
            s.executescript(SEMA)
            s.execute("ATTACH DATABASE ? AS y", (f"{yarim.resolve().as_uri()}?mode=ro",))
            s.execute("ATTACH DATABASE ? AS k", (f"{katalog.resolve().as_uri()}?mode=ro",))
            s.executescript(BIRLESTIR)
            s.executemany("INSERT INTO meta VALUES (?, ?)", sorted(meta.items()))
            s.commit()
            sayi = s.execute("SELECT count(*) FROM metin").fetchone()[0]
        gecici.replace(cikis)
    finally:
        gecici.unlink(missing_ok=True)
    return sayi


def yarim_ac(yarim: pathlib.Path) -> sqlite3.Connection:
    """İlerleme dosyası: bağ ya da olağan dışı dosyaysa ret (başka dosyaya yazılmaz); bozuk ya da
    yanlış şemalıysa (kendi önbelleğimiz) silinip baştan açılır."""
    if yarim.is_symlink() or (yarim.exists() and not yarim.is_file()):
        raise SystemExit(f"ilerleme dosyası olağan dosya değil ({yarim}); elle bak")
    y = sqlite3.connect(yarim)
    try:
        y.executescript(YARIM)
        y.execute("SELECT depo, kaynak, parca FROM ham LIMIT 0")
    except sqlite3.DatabaseError:
        y.close()
        print(f"ilerleme dosyası bozuktu, baştan: {yarim}", file=sys.stderr)
        yarim.unlink()
        y = sqlite3.connect(yarim)
        y.executescript(YARIM)
    return y


def kur(cikis: pathlib.Path, katalog: pathlib.Path, dizin: pathlib.Path) -> str:
    """Toplar, birleştirir, yazar; özet satırı döner."""
    if not katalog.is_file():
        raise SystemExit(f"katalog yok ({katalog}); önce: python -m omurga katalog-kur")
    yarim = cikis.with_suffix(".yarim")
    cikis.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(yarim_ac(yarim)) as y:
        y.execute("DELETE FROM ham")
        dizinden_topla(y, dizin)
        ikili = debian_topla(y)
        tldr_topla(y, [ikili, brew_adlari(katalog)], getir_bayt(TLDR, BASLIK, ARSIV_AZAMI))
        y.commit()
    tarih = datetime.now(UTC).date().isoformat()
    sayi = yaz(cikis, yarim, katalog, {"atif": ki.ATIF, "tarih": tarih})
    yarim.unlink()
    return f"{cikis}: {sayi} (depo, kaynak) satırı"


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: topla, birleştir, yaz; atıf ve lisans notu basılır."""
    ayr = argparse.ArgumentParser(prog="omurga ihtiyac-kur", description="İhtiyaç metnini üretir.")
    ayr.add_argument("--cikis", type=pathlib.Path, default=ki.ihtiyac_yolu())
    ayr.add_argument("--katalog", type=pathlib.Path, default=kc.katalog_yolu())
    ayr.add_argument("--dizin", type=pathlib.Path, default=kd.dizin_yolu())
    arg = ayr.parse_args(argv)
    try:
        print(kur(arg.cikis, arg.katalog, arg.dizin))
    except Taranamadi as hata:
        sys.exit(f"indirilemedi: {hata}; aynı komutla yeniden dene")
    print(f"Atıf ve lisans: {ki.ATIF}. Dosya yalnız bu makinede; dağıtılmaz.")


if __name__ == "__main__":
    main()
