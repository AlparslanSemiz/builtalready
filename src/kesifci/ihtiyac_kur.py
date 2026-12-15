"""İhtiyaç metni dosyasını üretir (`omurga/kesif_ihtiyac.py` okur). Tek komut, yerel katalog
(`kesif_katalog_kur`) önceden kurulu olmalı: `uv run python -m omurga.kesif_ihtiyac_kur`.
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
import io
import lzma
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
import urllib.parse
import zipfile
from datetime import UTC, datetime

from omurga import kesif_ihtiyac, kesif_katalog, kesif_tarif
from omurga.ag import Taranamadi, getir, getir_bayt, json_oku
from omurga.kurallar.kesif import REPO_ADI

KOK = "https://awesome.ecosyste.ms/api/v1"
TLDR = "https://github.com/tldr-pages/tldr/releases/latest/download/tldr.zip"
DEBIAN = "https://deb.debian.org/debian/dists/sid/main"
CEVIRI, KAYNAK = f"{DEBIAN}/i18n/Translation-en.bz2", f"{DEBIAN}/source/Sources.xz"
BASLIK = {"User-Agent": "need-index/1", "Accept": "application/json"}  # tarayıcı UA'sı 402 döner
LISTE_SECIMI = (("stars", 300), ("projects_count", 200))  # deneydeki seçim (477 liste)
ISTEK_BUTCESI, BEKLEME, SAYFA = 1200, 0.4, 1000  # deneyde 769 istek, 429 yok
SAYFA_AZAMI, ARSIV_AZAMI, ACIK_AZAMI = 128 << 20, 64 << 20, 512 << 20  # bayt
TLDR_SAYFA_AZAMI = 64 << 10  # tldr sayfası (bayt); depo × kaynak tarifi en çok 6000 karakter (SQL)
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
  SELECT r.id, r.ad, h.kaynak, substr(group_concat(h.parca, char(10)), 1, 6000),
  r.yildiz, r.dil FROM y.ham h JOIN kat r ON r.anahtar = h.depo GROUP BY h.depo, h.kaynak;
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
    urller = [x.get("url") for x in cevap if isinstance(x, dict)]
    yollar = [urllib.parse.urlparse(u).path.strip("/") for u in urller if isinstance(u, str)]
    return [y for y in yollar if REPO_ADI.fullmatch(y)]


def liste_topla(y: sqlite3.Connection, butce: Butce, yol: str) -> None:
    """Bir listenin bütün maddelerini sayfa sayfa okur, tarif parçalarını `ham`'a yazar; bitince
    `bitti`'ye işler (yarıda kalan liste sürdürmede baştan okunur, tekrar UNIQUE ile düşer)."""
    adres = f"{KOK}/lists/{urllib.parse.quote(yol, safe='')}/list_projects"
    for sayfa in range(1, 10_000):
        maddeler = butce.liste(f"{adres}?per_page={SAYFA}&page={sayfa}")
        satirlar = [
            (depo, "awesome", p)
            for depo, parcalar in map(kesif_tarif.awesome_parcalari, maddeler)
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


def ac(veri: bytes, acici: "bz2.BZ2Decompressor | lzma.LZMADecompressor") -> str:
    """Sıkıştırılmış gövdeyi en çok `ACIK_AZAMI` bayta açar; aşan ya da yarım arşiv `Taranamadi`."""
    try:
        acik = acici.decompress(veri, ACIK_AZAMI)
    except (OSError, EOFError, lzma.LZMAError) as hata:
        raise Taranamadi(f"arşiv açılamadı ({type(hata).__name__})") from hata
    if not acici.eof:
        raise Taranamadi("arşiv yarım ya da açılmış boyut sınırı aşıyor")
    return acik.decode("utf-8", "replace")


def debian_topla(y: sqlite3.Connection) -> dict[str, str]:
    """Debian uzun açıklamaları `ham`'a; ikili paket → depo haritası (tldr eşlemesi için) döner."""
    ikili = kesif_tarif.ikili_depolari(
        ac(getir_bayt(KAYNAK, BASLIK, ARSIV_AZAMI), lzma.LZMADecompressor())
    )
    ceviri = ac(getir_bayt(CEVIRI, BASLIK, ARSIV_AZAMI), bz2.BZ2Decompressor())
    tarifler = ((d, "debian", t) for d, t in kesif_tarif.debian_tarifleri(ceviri, ikili))
    y.executemany("INSERT OR IGNORE INTO ham VALUES (?, ?, ?)", tarifler)
    return ikili


def tldr_sayfalari(veri: bytes) -> list[tuple[str, str]]:
    """Zip'teki İngilizce sayfalar: (komut, metin). Üye diske açılmaz; yalnız `TLDR_YOLU` kalıbına
    uyan ad (yol kaçışı yok) ve en çok `TLDR_SAYFA_AZAMI` bayt okunur."""
    try:
        with zipfile.ZipFile(io.BytesIO(veri)) as arsiv:
            sayfalar = [_uye_oku(arsiv, uye) for uye in arsiv.infolist()]
    except (zipfile.BadZipFile, OSError, EOFError) as hata:
        raise Taranamadi(f"tldr arşivi bozuk ({type(hata).__name__})") from hata
    return [s for s in sayfalar if s]


def _uye_oku(arsiv: zipfile.ZipFile, uye: zipfile.ZipInfo) -> tuple[str, str] | None:
    m = kesif_tarif.TLDR_YOLU.fullmatch(uye.filename)
    if not m or uye.is_dir():
        return None
    with arsiv.open(uye) as dosya:
        govde = dosya.read(TLDR_SAYFA_AZAMI + 1)
    return (
        (m.group(1), govde.decode("utf-8", "replace")) if len(govde) <= TLDR_SAYFA_AZAMI else None
    )


def tldr_topla(y: sqlite3.Connection, adlar: list[dict[str, str]], veri: bytes) -> None:
    """tldr tariflerini `ham`'a yazar (eşleme `kesif_tarif.tldr_deposu`)."""
    for komut, metin in tldr_sayfalari(veri):
        bag, tarif = kesif_tarif.tldr_sayfasi(metin)
        if (depo := kesif_tarif.tldr_deposu(komut, bag, adlar)) and tarif:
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
        raise SystemExit(f"katalog yok ({katalog}); önce: kesif_katalog_kur")
    yarim = cikis.with_suffix(".yarim")
    cikis.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(yarim_ac(yarim)) as y:
        atlanan = awesome_topla(y, butce)
        y.execute("DELETE FROM ham WHERE kaynak IN ('debian', 'tldr')")
        ikili = debian_topla(y)
        tldr_topla(y, [ikili, brew_adlari(katalog)], getir_bayt(TLDR, BASLIK, ARSIV_AZAMI))
        y.commit()
    tarih = datetime.now(UTC).date().isoformat()
    meta = {"atif": kesif_ihtiyac.ATIF, "tarih": tarih, "atlanan_liste": str(len(atlanan))}
    sayi = yaz(cikis, yarim, katalog, meta)
    yarim.unlink()
    return f"{cikis}: {sayi} (depo, kaynak) satırı; bu koşuda {butce.sayac} awesome isteği" + (
        f"; atlanan liste {len(atlanan)}" if atlanan else ""
    )


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: topla (sürdürülebilir), birleştir, yaz; atıf ve lisans notu basılır."""
    ayr = argparse.ArgumentParser(prog="kesif_ihtiyac_kur", description="İhtiyaç metnini üretir.")
    ayr.add_argument("--cikis", type=pathlib.Path, default=kesif_ihtiyac.ihtiyac_yolu())
    ayr.add_argument("--katalog", type=pathlib.Path, default=kesif_katalog.katalog_yolu())
    arg = ayr.parse_args(argv)
    try:
        print(kur(arg.cikis, arg.katalog, Butce()))
    except Durdu as hata:
        sys.exit(f"durdu: {hata}; ilerleme saklı, aynı komutla sürdür (ör. bir saat sonra)")
    except Taranamadi as hata:
        sys.exit(f"indirilemedi: {hata}; ilerleme saklı, aynı komutla sürdür")
    print(f"Atıf ve lisans: {kesif_ihtiyac.ATIF}. Dosya yalnız bu makinede; dağıtılmaz.")


if __name__ == "__main__":
    main()
