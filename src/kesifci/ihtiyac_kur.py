"""İhtiyaç metni dosyasını üretir (`omurga/kesif/ihtiyac.py` okur). Tek komut, yerel katalog
(`katalog_kur`) önceden kurulu olmalı: `uv run python -m omurga.kesif.ihtiyac_kur`.
Kaynaklar resmî yollarından (`omurga.ag` ile; sade istemci adı, kimlik ya da e-posta yok):
(1) awesome.ecosyste.ms API (CC BY-SA 4.0): en çok yıldızlı ve en büyük listeler, maddeleri sayfa
sayfa; anonim sınır saatte 5.000 istek, tek koşuda en çok `ISTEK_BUTCESI`; 429'da ya da bütçe
dolunca ilerleme yarım dosyada kalır, aynı komut kaldığı yerden sürer. Ham JSON diske yazılmaz:
sayfa bellekte ayrıştırılır, yalnız tarif parçaları saklanır. (2) tldr-pages sürüm arşivi (CC BY
4.0), İngilizce sayfalar. (3) Debian sid `Translation-en` ve `Sources` (açıklama lisansı paketin
lisansı). İndirilen her şey güvenilmeyen veridir: yalnız ayrıştırılır, arşiv üyesi diske açılmaz
(yol kalıbı ve boyut sınırı), sıkıştırılmış ve açılmış boyut sınırlı. Yalnız katalogdaki depolar
yazılır (ad, yıldız, dil katalogdan); FTS5 geçici dosyaya yazılır, bitince yerine konur."""

import argparse
import bz2
import contextlib
import lzma
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
import urllib.parse
from datetime import UTC, datetime

from omurga.kesif import ihtiyac as ki
from omurga.kesif import ihtiyac_arsiv as arsiv
from omurga.kesif import katalog as kc
from omurga.kesif import tarif as kt
from omurga.kesif._dis import Taranamadi, getir, getir_bayt, json_oku
from omurga.kesif.kurallar.temel import REPO_ADI

KOK = "https://awesome.ecosyste.ms/api/v1"
TLDR = "https://github.com/tldr-pages/tldr/releases/latest/download/tldr.zip"
DEBIAN = "https://deb.debian.org/debian/dists/sid/main"
CEVIRI, KAYNAK = f"{DEBIAN}/i18n/Translation-en.bz2", f"{DEBIAN}/source/Sources.xz"
BASLIK = {"User-Agent": "need-index/1", "Accept": "application/json"}  # tarayıcı UA'sı 402 döner
LISTE_SECIMI = (("stars", 300), ("projects_count", 200))  # deneydeki seçim (477 liste)
ISTEK_BUTCESI, BEKLEME, SAYFA = 1200, 0.4, 1000  # deneyde 769 istek, 429 yok
SAYFA_AZAMI, ARSIV_AZAMI = 128 << 20, 64 << 20  # bayt
uyu = time.sleep  # sınamada sahtesi konur
YARIM = """
CREATE TABLE IF NOT EXISTS ham(depo TEXT, kaynak TEXT, parca TEXT, UNIQUE(depo, kaynak, parca));
CREATE TABLE IF NOT EXISTS bitti(liste TEXT PRIMARY KEY);
"""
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


class Durdu(Exception):
    """awesome.ecosyste.ms 429 döndü ya da istek bütçesi doldu: ilerleme saklı, sürdürülür."""


class Butce:
    """Tek koşunun awesome isteği sayacı; her istekten sonra `BEKLEME`, 429'da `Durdu`."""

    def __init__(self, azami: int = ISTEK_BUTCESI) -> None:
        """Sayaç sıfırdan; en çok `azami` istek."""
        self.sayac, self.azami = 0, azami

    def liste(self, url: str) -> list:
        """JSON dizi cevabı (bellekte ayrıştırılır, diske yazılmaz)."""
        if self.sayac >= self.azami:
            raise Durdu(f"istek bütçesi doldu ({self.azami})")
        self.sayac += 1
        try:
            return json_oku(getir(url, BASLIK, SAYFA_AZAMI), list)
        except Taranamadi as hata:
            if "429" in str(hata):
                raise Durdu(f"429 ({self.sayac}. istek)") from hata
            raise
        finally:
            uyu(BEKLEME)


def listeleri_sec(butce: Butce) -> list[str]:
    """Seçilecek awesome listelerinin depo yolları ("sahip/ad"), tekrarsız."""
    secilen: dict[str, None] = {}
    for sira, adet in LISTE_SECIMI:
        for sayfa in range(1, adet // 100 + 1):
            q = {"per_page": 100, "sort": sira, "order": "desc", "page": sayfa}
            cevap = butce.liste(f"{KOK}/lists?{urllib.parse.urlencode(q)}")
            secilen.update(dict.fromkeys(liste_yollari(cevap)))
    return list(secilen)


def liste_yollari(cevap: list) -> list[str]:
    """Liste dizininden geçerli depo yolları (güvenilmeyen cevap: biçim dışı satır düşer)."""
    yollar = []
    for x in cevap:
        url = x.get("url") if isinstance(x, dict) else None
        with contextlib.suppress(ValueError):  # bozuk adres ("https://[bad"): kayıt düşer
            yollar.append(
                urllib.parse.urlparse(url).path.strip("/") if isinstance(url, str) else ""
            )
    return [y for y in yollar if REPO_ADI.fullmatch(y)]


def liste_topla(y: sqlite3.Connection, butce: Butce, yol: str) -> None:
    """Bir listenin bütün maddelerini sayfa sayfa okur, tarif parçalarını `ham`'a yazar; bitince
    `bitti`'ye işler (yarıda kalan liste sürdürmede baştan okunur, tekrar UNIQUE ile düşer)."""
    adres = f"{KOK}/lists/{urllib.parse.quote(yol, safe='')}/list_projects"
    for sayfa in range(1, 10_000):
        maddeler = butce.liste(f"{adres}?per_page={SAYFA}&page={sayfa}")
        satirlar = [
            (depo, "awesome", p)
            for depo, parcalar in map(kt.awesome_parcalari, maddeler)
            for p in parcalar
        ]
        y.executemany("INSERT OR IGNORE INTO ham VALUES (?, ?, ?)", satirlar)
        if len(maddeler) < SAYFA:
            break
    y.execute("INSERT OR IGNORE INTO bitti VALUES (?)", (yol,))
    y.commit()


def awesome_topla(y: sqlite3.Connection, butce: Butce) -> list[str]:
    """Bitmemiş listeleri toplar; alınamayan (404 vb.) listeler atlanır ve döner."""
    atlanan = []
    bitti = {r[0] for r in y.execute("SELECT liste FROM bitti")}
    for yol in [ad for ad in listeleri_sec(butce) if ad not in bitti]:
        try:
            liste_topla(y, butce, yol)
        except Taranamadi as hata:
            atlanan.append(f"{yol}: {str(hata)[:60]}")
    return atlanan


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
        y.execute("SELECT liste FROM bitti LIMIT 0")
    except sqlite3.DatabaseError:
        y.close()
        print(f"ilerleme dosyası bozuktu, baştan: {yarim}", file=sys.stderr)
        yarim.unlink()
        y = sqlite3.connect(yarim)
        y.executescript(YARIM)
    return y


def kur(cikis: pathlib.Path, katalog: pathlib.Path, butce: Butce) -> str:
    """Toplar, birleştirir, yazar; özet satırı döner. 429 ya da bütçe sonunda `Durdu`."""
    if not katalog.is_file():
        raise SystemExit(f"katalog yok ({katalog}); önce: python -m omurga.kesif.katalog_kur")
    yarim = cikis.with_suffix(".yarim")
    cikis.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(yarim_ac(yarim)) as y:
        atlanan = awesome_topla(y, butce)
        y.execute("DELETE FROM ham WHERE kaynak IN ('debian', 'tldr')")
        ikili = debian_topla(y)
        tldr_topla(y, [ikili, brew_adlari(katalog)], getir_bayt(TLDR, BASLIK, ARSIV_AZAMI))
        y.commit()
    tarih = datetime.now(UTC).date().isoformat()
    meta = {"atif": ki.ATIF, "tarih": tarih, "atlanan_liste": str(len(atlanan))}
    sayi = yaz(cikis, yarim, katalog, meta)
    yarim.unlink()
    return f"{cikis}: {sayi} (depo, kaynak) satırı; bu koşuda {butce.sayac} awesome isteği" + (
        f"; atlanan liste {len(atlanan)}" if atlanan else ""
    )


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: topla (sürdürülebilir), birleştir, yaz; atıf ve lisans notu basılır."""
    ayr = argparse.ArgumentParser(
        prog="python -m omurga.kesif.ihtiyac_kur", description="İhtiyaç metnini üretir."
    )
    ayr.add_argument("--cikis", type=pathlib.Path, default=ki.ihtiyac_yolu())
    ayr.add_argument("--katalog", type=pathlib.Path, default=kc.katalog_yolu())
    arg = ayr.parse_args(argv)
    try:
        print(kur(arg.cikis, arg.katalog, Butce()))
    except Durdu as hata:
        sys.exit(f"durdu: {hata}; ilerleme saklı, aynı komutla sürdür (ör. bir saat sonra)")
    except Taranamadi as hata:
        sys.exit(f"indirilemedi: {hata}; ilerleme saklı, aynı komutla sürdür")
    print(f"Atıf ve lisans: {ki.ATIF}. Dosya yalnız bu makinede; dağıtılmaz.")


if __name__ == "__main__":
    main()
