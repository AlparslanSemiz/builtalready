"""Kaynak dizini (I-408): insanların araç topladığı derlemelerin (awesome listeleri, CNCF landscape,
GitHub Explore, fmhy'nin yazılım sayfaları, Stack Exchange softwarerecs; kayıt `hublar.toml`)
satırları yerel SQLite FTS5 dosyasında. Ortak şema: hub, bölüm yolu ve adresi, ad, adres,
açıklama; GitHub deposuysa `depo`, katalogdaysa `yildiz` (yoksa "katalogda yok"). Katalog dışı ve
GitHub dışı araç da kalır. Aracın kaç bağımsız hub'da geçtiği `arac` tablosunda ("N listede":
kalite sinyali, hakeme gitmez). Adresi bölüm adresiyle aynı satır (konu sayfası, soru) araç
değil maden adresidir. Ürüne varsayılan açık, hiçbir şeyi bozmadan (`acik`; `KESIF_KAYNAK_DIZINI=0`
kapatır, dosya yoksa davranış dizinsizle aynı): yuva ve komşular (`kaynak_yuva`),
`maden_haritasi` (web üreticisine "önce şu sayfalara bak", `web.py`). Graf yok: FTS5 ve düz
SQL. Dosya depo dışında: `KESIF_KAYNAK_DOSYA` ya da `~/.cache/kesifci/kaynak-dizini/dizin.db`;
üretimi `kaynak_kur`. Salt okur, sorgu parametreli, terimler tırnaklı FTS5 dizgesi
(`katalog.fts_ifadesi`)."""

import contextlib
import json
import os
import pathlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, NamedTuple

from kesifci import kaynak_okur as ko
from kesifci import kaynaklari as kk
from kesifci._dis import Uygulanamaz
from kesifci.katalog import fts_ifadesi
from kesifci.kurallar import siralama
from kesifci.kurallar.temel import Aday, bos_aday, depo_mu
from kesifci.tarif import github_adi

DERIN, HARITA_ILK, KOMSU_ILK = 50, 5, 10
LISTE_SOZU, LISTE_HARF = 2, 300  # araç başına liste açıklaması (hakemin ek kanıtı)
# Satırların bu payından çoğunda geçen terim ayırt etmez (bm25 ağırlığı < 1,7; dizinde rozetli bölüm
# yolundan https, github, awesome) ama eşleşmeyi 3-5 kat büyütür: sorgudan atılır
SIK_ORAN = 0.15
SAY = "SELECT count(*) FROM ara WHERE ara MATCH ?"
SATIR_SAYISI = (  # dizinlemede yazılır (saymak soğukta ≈ 0,15 sn); en büyük rowid sayı değildir
    "SELECT coalesce((SELECT deger FROM ilerleme WHERE anahtar = 'satir_sayisi'), "
    "(SELECT count(*) FROM satir))"
)
DAR = (2, 40)  # komşuluk sayılan bölümün araç sayısı aralığı
SEMA = """
CREATE TABLE IF NOT EXISTS hub(ad TEXT PRIMARY KEY, adres TEXT, kayit TEXT, lisans TEXT,
  tarih TEXT);
CREATE TABLE IF NOT EXISTS bolum(id INTEGER PRIMARY KEY, parca TEXT, hub TEXT, yol TEXT,
  adres TEXT, UNIQUE(parca, yol, adres));
CREATE TABLE IF NOT EXISTS satir(id INTEGER PRIMARY KEY, bolum INT, ad TEXT, adres TEXT,
  aciklama TEXT, anahtar TEXT, depo TEXT, yildiz INT);
CREATE INDEX IF NOT EXISTS satir_bolum ON satir(bolum);
CREATE INDEX IF NOT EXISTS satir_anahtar ON satir(anahtar);
CREATE VIEW IF NOT EXISTS tam AS SELECT s.*, b.id AS bolum_no, b.hub, b.yol AS bolum_yolu,
  b.adres AS bolum_adres FROM satir s JOIN bolum b ON b.id = s.bolum;
CREATE TABLE IF NOT EXISTS bitti(parca TEXT PRIMARY KEY, satir INT, tarih TEXT);
CREATE TABLE IF NOT EXISTS ilerleme(anahtar TEXT PRIMARY KEY, deger TEXT);
"""  # bölüm ayrı tablo: yol ve adres satır başına tekrarlanmaz (dosya ≈ %35 küçük)
# FTS5 yardımcı işlevi (bm25) toplamda kullanılamaz: önce satır puanları (`e`; yalnız satır no ve
# puan: geniş sütunlar yalnız seçilen araçlar için okunur), sonra toplam. Bölüm adı yarım ağırlıkta:
# bölümdeki her satırda aynıdır, aracın kendi sözü değildir
PUAN = (
    "WITH e AS MATERIALIZED (SELECT rowid AS id, bm25(ara, 1.0, 1.0, 0.5) AS p FROM ara "
    "WHERE ara MATCH ?) "
)
# Araç başına EN İYİ satır (toplam değil: çok listede geçen ünlü araç ve gürültü liste her sorguda
# öne geçiyordu; geliştirme setinde kısa ilk 10: 10 → 16/20) × log yıldız × log bağımsız hub
# (kurulumda satır başına `sira.carpan`). SQLite `min` ile seçilen satırın öteki sütunları da o
# satırdandır. Sıra dar tabloyla bulunur, ad ve açıklama yalnız ilk `?` araç için okunur (geniş
# satır okuması süreyi 3-10 kat uzatıyordu)
ARACLAR = (
    ", y AS (SELECT r.arac, e.id, min(e.p) AS p, r.carpan FROM e JOIN sira r ON r.id = e.id "
    "GROUP BY r.arac ORDER BY min(e.p) * r.carpan LIMIT ?) "
    "SELECT s.depo, s.ad, s.adres, s.aciklama, s.yildiz, b.hub, b.yol, h.lisans, y.p, "
    "a.hub_sayisi FROM y JOIN satir s ON s.id = y.id JOIN bolum b ON b.id = s.bolum "
    "JOIN hub h ON h.ad = b.hub JOIN arac a ON a.id = y.arac ORDER BY y.p * y.carpan"
)
HARITA = (  # bölüm başına: eşleşen satır puanları toplamı / √bölüm boyu (dev bölüm
    # bastırmaz); kopya liste kümesinden bölüm bir kez; yalnız https ve hub'ın kayıtlı adresiyle
    # başlayan adres; `min`: grubun adresi en iyi eşleşen satırınki
    "SELECT b.adres, min(e.p) FROM e "
    "JOIN satir s ON s.id = e.id JOIN bolum b ON b.id = s.bolum JOIN hub h ON h.ad = b.hub "
    "LEFT JOIN hub_kume k ON k.hub = b.hub WHERE b.adres LIKE 'https://%' "
    "AND substr(b.adres, 1, length(h.adres)) = h.adres GROUP BY coalesce(k.kume, b.hub), b.yol "
    "ORDER BY sum(e.p) / sqrt((SELECT count(*) FROM satir t WHERE t.bolum = b.id)) LIMIT ?"
)
KOMSULAR = (  # aracın dar bölümlerindeki öteki araçlar; birlikte geçtikleri bağımsız bölüm sayısı
    "WITH b AS (SELECT DISTINCT bolum FROM tam WHERE anahtar = ? AND adres != bolum_adres), "
    "u AS (SELECT s.* FROM tam s WHERE s.bolum IN b AND s.adres != s.bolum_adres), "
    "d AS (SELECT bolum FROM u GROUP BY bolum HAVING count(DISTINCT anahtar) BETWEEN ? AND ?) "
    "SELECT min(u.depo), "
    "count(DISTINCT coalesce(k.kume, u.hub) || char(31) || u.bolum_yolu) AS c FROM u "
    "LEFT JOIN hub_kume k ON k.hub = u.hub WHERE u.bolum IN d AND u.anahtar != ? "
    "GROUP BY u.anahtar ORDER BY c DESC, u.anahtar LIMIT ?"
)

LISTEDE = "SELECT anahtar, hub_sayisi FROM arac WHERE anahtar IN (SELECT value FROM json_each(?))"
BIRLESIK = (  # birkaç adın (yeniden adlandırılan depo) bağımsız hub sayısı, `arac` kuralıyla
    "SELECT count(DISTINCT CASE WHEN s.hub NOT IN (SELECT hub FROM cop_hub) "
    "THEN coalesce(k.kume, s.hub) END) FROM tam s LEFT JOIN hub_kume k ON k.hub = s.hub "
    "WHERE s.anahtar IN (SELECT value FROM json_each(?)) AND s.adres != s.bolum_adres"
)

ACIKLAMALAR = (  # aracın liste açıklamaları (çöp listeler hariç), uzundan kısaya
    "SELECT DISTINCT s.anahtar, s.aciklama FROM tam s WHERE s.anahtar IN (SELECT value FROM "
    "json_each(?)) AND s.adres != s.bolum_adres AND s.hub NOT IN (SELECT hub FROM cop_hub) "
    "ORDER BY length(s.aciklama) DESC"
)


class Hub(NamedTuple):
    """Dizindeki hub: ad (ör. bir awesome listesi), adres, kayıttaki üst kaydı, lisans."""

    ad: str
    adres: str
    kayit: str
    lisans: str


def dizin_yolu() -> pathlib.Path:
    """Dizin dosyası: `KESIF_KAYNAK_DOSYA` ya da `~/.cache/kesifci/kaynak-dizini/dizin.db`."""
    if yol := os.environ.get("KESIF_KAYNAK_DOSYA"):
        return pathlib.Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(kok) / "kesifci" / "kaynak-dizini" / "dizin.db"


def yaz(b: sqlite3.Connection, parca: str, hub: Hub, satirlar: list[ko.Satir]) -> None:
    """Parçanın satırlarını yazar (aynı parçanın eski satırları silinir: tazeleme yerinde) ve
    parçayı bitti işler. Commit çağıranda."""
    tarih = datetime.now(UTC).date().isoformat()
    b.execute("INSERT OR REPLACE INTO hub VALUES (?, ?, ?, ?, ?)", (*hub, tarih))
    parca_sil(b, parca)
    no: dict[tuple[str, str], int] = {}
    for s in satirlar:
        if (s.bolum, s.bolum_adres) not in no:
            no[s.bolum, s.bolum_adres] = (
                b.execute(
                    "INSERT INTO bolum(parca, hub, yol, adres) VALUES (?, ?, ?, ?)",
                    (parca, hub.ad, s.bolum, s.bolum_adres),
                ).lastrowid
                or 0
            )
    b.executemany(
        "INSERT INTO satir(bolum, ad, adres, aciklama, anahtar, depo) VALUES (?, ?, ?, ?, ?, ?)",
        [(no[s.bolum, s.bolum_adres], s.ad, s.adres, s.aciklama, ko.anahtar(s.adres),
          github_adi(s.adres)) for s in satirlar],
    )  # fmt: skip
    b.execute("INSERT OR REPLACE INTO bitti VALUES (?, ?, ?)", (parca, len(satirlar), tarih))


def parca_sil(b: sqlite3.Connection, parca: str) -> None:
    """Parçanın satırları, bölümleri ve bitti işareti silinir. Commit çağıranda."""
    b.execute("DELETE FROM satir WHERE bolum IN (SELECT id FROM bolum WHERE parca = ?)", (parca,))
    b.execute("DELETE FROM bolum WHERE parca = ?", (parca,))
    b.execute("DELETE FROM bitti WHERE parca = ?", (parca,))


@contextlib.contextmanager
def _baglan(yol: pathlib.Path | None) -> Iterator[sqlite3.Connection]:
    yol = yol or dizin_yolu()
    if not yol.is_file():
        raise Uygulanamaz(f"kaynak dizini yok ({yol}; kur: kesifci kaynak-kur)")
    try:
        with contextlib.closing(
            sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True)
        ) as b:
            yield b
    except sqlite3.Error as hata:  # SQLite iletisi dosyadaki metni taşıyabilir: yalnız sınıf adı
        neden = type(hata).__name__
        raise Uygulanamaz(f"kaynak dizini bozuk ya da kuruluyor ({neden})") from hata


def _sorgula(sql: str, sorgu: str, sinir: int, yol: pathlib.Path | None) -> list[tuple]:
    terimler = sorted({t for k in siralama.kumeler(sorgu, kk.sozluk()) for t in k if t.strip()})
    if not terimler:
        return []
    with _baglan(yol) as b:
        return b.execute(sql, (_seyrekler(b, terimler), sinir)).fetchall()


def _seyrekler(b: sqlite3.Connection, terimler: list[str]) -> str:
    """Terimlerin FTS5 ifadesi (VEYA), satırların `SIK_ORAN`'ından çoğunda geçenler atılmış; hepsi
    sıksa en seyreği kalır."""
    esik = int(b.execute(SATIR_SAYISI).fetchone()[0]) * SIK_ORAN
    sayi = {t: b.execute(SAY, (fts_ifadesi([{t}]),)).fetchone()[0] for t in terimler}
    return fts_ifadesi(
        [{t for t in terimler if sayi[t] <= esik} or {min(terimler, key=lambda t: sayi[t])}]
    )


def _etiket(hub: str, bolum: str, yildiz: object, ek: list[str]) -> str:
    """Aday kaynağı: hub › bölüm, (liste sayısı, katalogda yoksa işaret, CC BY lisansında atıf)."""
    ek = [*ek, *(["katalogda yok"] if yildiz is None else [])]
    return f"dizin: {hub} › {bolum or '-'}"[:90] + f" ({', '.join(ek)})"


def aday_listesi(sorgu: str, derin: int = DERIN, yol: pathlib.Path | None = None) -> list[Aday]:
    """Sorguyla eşleşen araçlar (en çok `derin`), sıralı aday satırları; GitHub deposu `sahip/ad`
    adıyla, değilse adresinin host ve yoluyla (listedeki ad serbest metindir: yalnız arama
    metninde kalır). Dosya yoksa ya da bozuksa `Uygulanamaz`."""
    adaylar = []
    for depo, ad, adres, aciklama, yildiz, hub, bolum, lisans, _, sayi in _sorgula(
        PUAN + ARACLAR, sorgu, derin, yol
    ):
        aday = (
            bos_aday(depo, f"https://github.com/{depo}")
            if depo
            else bos_aday(ko.gorunen_ad(adres), adres)
        )
        atif = [lisans] if str(lisans).startswith("CC-BY") else []
        adaylar.append(aday | {
            "metin": f"{ad} {aciklama} {bolum}", "aciklama": aciklama or "?",
            "kaynak": [_etiket(hub, bolum, yildiz, [f"{sayi} listede", *atif])],
            "katalogda": yildiz is not None, "listede": sayi,
        })  # fmt: skip
    return adaylar


def maden_haritasi(sorgu: str, ilk: int = HARITA_ILK, yol: pathlib.Path | None = None) -> list[str]:
    """İhtiyaca en ilgili hub bölümlerinin adresleri (en çok `ilk`; web üreticisine "önce şu
    sayfalara bak"). Yalnız https ve hub'ın kayıtlı adresiyle başlayan bölüm adresi (dizin kendi
    kurduğu adresi verir). Dosya yoksa ya da bozuksa `Uygulanamaz`."""
    return [adres for adres, _ in _sorgula(PUAN + HARITA, sorgu, ilk, yol)]


def komsular(arac: str, ilk: int = KOMSU_ILK, yol: pathlib.Path | None = None) -> list[str]:
    """Aracın (`sahip/ad` ya da adres) aynı hub'ın dar bölümlerindeki (`DAR` araçlı) ilk `ilk`
    komşusundan GitHub depoları (`sahip/ad`), birlikte geçtikleri bağımsız bölüm sayısına göre
    (kopya liste kümesi tek sayılır; I-397). Dosya yoksa ya da bozuksa `Uygulanamaz`."""
    anahtar_ = _anahtar(arac)
    with _baglan(yol) as b:
        satirlar = b.execute(KOMSULAR, (anahtar_, *DAR, anahtar_, ilk)).fetchall()
    return [depo for depo, _ in satirlar if depo]


def _anahtar(arac: str) -> str:
    """Dizindeki araç kimliği: adresse `kaynak_okur.anahtar`, `sahip/ad` ise küçük harf."""
    return ko.anahtar(arac) if "://" in arac else arac.strip().lower()


def acik() -> bool:
    """Dizin ürüne katılır mı: varsayılan açık, `KESIF_KAYNAK_DIZINI=0` kapatır; dosya yoksa
    kapalı (hata yok, davranış dizinsizle aynı)."""
    return os.environ.get("KESIF_KAYNAK_DIZINI") != "0" and dizin_yolu().is_file()


def liste_sayilari(
    adaylar: list[Aday], yol: pathlib.Path | None = None, takma: dict[str, set[str]] | None = None
) -> None:
    """Her adaya dizinde kaç bağımsız listede geçtiği (`listede`; yalnız gösterim, sıra ve hakem
    görmez). Bilinen yeniden adlandırmada (`takma`: yeni ad → eski adlar, doğrulamadan) iki adın
    listeleri birleşir; bilinmiyorsa ad olduğu gibi sayılır. Dosya yoksa ya da bozuksa
    `Uygulanamaz`."""
    anahtarlar = {_anahtar(a["ad"] if depo_mu(a["ad"]) else a["link"]): a for a in adaylar}
    with _baglan(yol) as b:
        for anahtar_, sayi in b.execute(LISTEDE, (json.dumps(list(anahtarlar)),)):
            anahtarlar[anahtar_]["listede"] = sayi
        for yeni, eskiler in (takma or {}).items():
            if yeni in anahtarlar:
                adlar = json.dumps([yeni, *eskiler])
                anahtarlar[yeni]["listede"] = b.execute(BIRLESIK, (adlar,)).fetchone()[0]


def aciklamalar(adlar: list[str], yol: pathlib.Path | None = None) -> dict[str, str]:
    """Aracın adı (küçük harf) → bağımsız listelerdeki en uzun `LISTE_SOZU` açıklaması (hakemin ek
    kanıtı, `ek_kanit`); listede olmayan araç dönmez."""
    sonuc: dict[str, list[str]] = {}
    with _baglan(yol) as b:
        for anahtar_, metin in b.execute(ACIKLAMALAR, (json.dumps([a.lower() for a in adlar]),)):
            sozler = sonuc.setdefault(anahtar_, [])
            duz = " ".join(str(metin or "").split())[:LISTE_HARF]
            if duz and len(sozler) < LISTE_SOZU and not any(duz in s for s in sozler):
                sozler.append(duz)
    return {a: "\n".join(s) for a, s in sonuc.items() if s}


def sinav_tara(sorgu: str, _model: object = None) -> dict[str, Any]:
    """Sınavın `--yalniz-dizin` kanalı: yalnız dizinin aday listesi (ağsız, modelsiz), sınavın
    beklediği sonuç biçiminde; dosya yoksa ya da bozuksa kanal taranamadı (ölçülemez)."""
    sonuc: dict[str, Any] = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": [],
                             "uygulanamaz": {}, "model": ""}  # fmt: skip
    try:
        sonuc["adaylar"] = aday_listesi(sorgu)
        sonuc["bakilan_kaynaklar"].append("kaynak-dizini")
    except Uygulanamaz as hata:
        sonuc["taranamadi"]["kaynak-dizini"] = str(hata)[:120]
    return sonuc
