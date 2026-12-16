"""Kaynak dizini (I-408): insanların araç topladığı derlemelerin (awesome listeleri, CNCF landscape,
GitHub Explore, fmhy'nin yazılım sayfaları, Stack Exchange softwarerecs; kayıt `hublar.toml`)
satırları yerel SQLite FTS5 dosyasında. Ortak şema: hub, bölüm yolu ve adresi, ad, adres,
açıklama; GitHub deposuysa `depo`, katalogdaysa `yildiz` (yoksa "katalogda yok"). Katalog dışı ve
GitHub dışı araç da kalır; ölü ya da arşivli olan sorgu anında ürünün canlı doğrulamasıyla düşer,
dizinde tahminle silinmez. Aracın kaç bağımsız hub'da geçtiği `arac` tablosunda (kalite sinyali).
Adresi bölüm adresiyle aynı satır (konu sayfası, soru) araç değil maden adresidir. İki kullanım:
`aday_listesi` (ürüne `LONCA_KAYNAK_DIZINI=1` ile girer; varsayılan kapalı), `maden_haritasi`
(ihtiyaca en ilgili hub ve bölümler: web aramalı modele "önce şu sayfalara bak") ve `komsular`
(bir aracın dar bölümlerdeki komşuları: "yanındakilere de bak"). Graf yok: FTS5 ve düz SQL.
Dosya depo dışında: `LONCA_KAYNAK_DOSYA` ya da `~/.cache/lonca/kaynak-dizini/dizin.db`;
üretimi `kaynak_kur`. Salt okur, sorgu parametreli, terimler tırnaklı FTS5 dizgesi
(`katalog.fts_ifadesi`)."""

import contextlib
import os
import pathlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, NamedTuple

from omurga.kesif import kaynak_okur as ko
from omurga.kesif import kaynaklari as kk
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.katalog import fts_ifadesi
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.temel import Aday, bos_aday
from omurga.kesif.tarif import github_adi

DERIN, KANAL_AZAMI, HARITA_ILK, KOMSU_ILK = 50, 15, 5, 10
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
# FTS5 yardımcı işlevi (bm25) toplamda kullanılamaz: önce satır puanları (`e`), sonra toplam
ESLESEN = (
    "WITH e AS MATERIALIZED (SELECT s.*, h.lisans, bm25(ara) AS p FROM ara "
    "JOIN tam s ON s.id = ara.rowid JOIN hub h ON h.ad = s.hub WHERE ara MATCH ?) "
)
ARACLAR = (  # araç başına: satır puanları toplamı × log yıldız × log bağımsız hub sayısı
    "SELECT e.depo, e.ad, e.adres, e.aciklama, e.yildiz, e.hub, e.bolum_yolu, e.lisans, "
    "min(e.p), coalesce(a.hub_sayisi, 1) FROM e LEFT JOIN arac a ON a.anahtar = e.anahtar "
    "WHERE e.adres != e.bolum_adres GROUP BY e.anahtar "
    "ORDER BY sum(e.p) * log10(coalesce(e.yildiz, 0) + 10) * log2(coalesce(a.hub_sayisi, 1) + 1) "
    "LIMIT ?"
)
HARITA = (  # bölüm başına: eşleşen satır puanları toplamı / √bölüm boyu (dev bölüm bastırmaz);
    # kopya liste kümesinden bölüm bir kez
    "SELECT e.hub, e.bolum_yolu, e.bolum_adres, e.lisans, count(*), e.ad, min(e.p) FROM e "
    "LEFT JOIN hub_kume k ON k.hub = e.hub GROUP BY coalesce(k.kume, e.hub), e.bolum_yolu "
    "ORDER BY sum(e.p) / sqrt((SELECT count(*) FROM satir t WHERE t.bolum = e.bolum_no)) "
    "LIMIT ?"
)
KOMSULAR = (  # aracın dar bölümlerindeki öteki araçlar; birlikte geçtikleri bağımsız bölüm sayısı
    "WITH b AS (SELECT DISTINCT bolum FROM tam WHERE anahtar = ? AND adres != bolum_adres), "
    "u AS (SELECT s.* FROM tam s WHERE s.bolum IN b AND s.adres != s.bolum_adres), "
    "d AS (SELECT bolum FROM u GROUP BY bolum HAVING count(DISTINCT anahtar) BETWEEN ? AND ?) "
    "SELECT u.anahtar, min(u.ad), min(u.adres), min(u.depo), "
    "count(DISTINCT coalesce(k.kume, u.hub) || char(31) || u.bolum_yolu) AS c FROM u "
    "LEFT JOIN hub_kume k ON k.hub = u.hub WHERE u.bolum IN d AND u.anahtar != ? "
    "GROUP BY u.anahtar ORDER BY c DESC, u.anahtar LIMIT ?"
)


class Hub(NamedTuple):
    """Dizindeki hub: ad (ör. bir awesome listesi), adres, kayıttaki üst kaydı, lisans."""

    ad: str
    adres: str
    kayit: str
    lisans: str


def dizin_yolu() -> pathlib.Path:
    """Dizin dosyası: `LONCA_KAYNAK_DOSYA` ya da `~/.cache/lonca/kaynak-dizini/dizin.db`."""
    if yol := os.environ.get("LONCA_KAYNAK_DOSYA"):
        return pathlib.Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(kok) / "lonca" / "kaynak-dizini" / "dizin.db"


def yaz(b: sqlite3.Connection, parca: str, hub: Hub, satirlar: list[ko.Satir]) -> None:
    """Parçanın satırlarını yazar (aynı parçanın eski satırları silinir: tazeleme yerinde) ve
    parçayı bitti işler. Commit çağıranda."""
    tarih = datetime.now(UTC).date().isoformat()
    b.execute("INSERT OR REPLACE INTO hub VALUES (?, ?, ?, ?, ?)", (*hub, tarih))
    b.execute("DELETE FROM satir WHERE bolum IN (SELECT id FROM bolum WHERE parca = ?)", (parca,))
    b.execute("DELETE FROM bolum WHERE parca = ?", (parca,))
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


@contextlib.contextmanager
def _baglan(yol: pathlib.Path | None) -> Iterator[sqlite3.Connection]:
    yol = yol or dizin_yolu()
    if not yol.is_file():
        raise Uygulanamaz(f"kaynak dizini yok ({yol}; kur: python -m omurga kaynak-kur)")
    try:
        with contextlib.closing(
            sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True)
        ) as b:
            yield b
    except sqlite3.Error as hata:  # SQLite iletisi dosyadaki metni taşıyabilir: yalnız sınıf adı
        neden = type(hata).__name__
        raise Uygulanamaz(f"kaynak dizini bozuk ya da kuruluyor ({neden})") from hata


def _sorgula(sql: str, sorgu: str, sinir: int, yol: pathlib.Path | None) -> list[tuple]:
    ifade = fts_ifadesi(siralama.kumeler(sorgu, kk.sozluk()))
    if not ifade:
        return []
    with _baglan(yol) as b:
        return b.execute(sql, (ifade, sinir)).fetchall()


def _etiket(hub: str, bolum: str, yildiz: object, ek: list[str]) -> str:
    """Aday kaynağı: hub › bölüm, (hub sayısı, katalogda yoksa işaret, CC BY lisansında atıf)."""
    ek = [*ek, *(["katalogda yok"] if yildiz is None else [])]
    return f"dizin: {hub} › {bolum or '-'}"[:90] + f" ({', '.join(ek)})"


def aday_listesi(sorgu: str, derin: int = DERIN, yol: pathlib.Path | None = None) -> list[Aday]:
    """Sorguyla eşleşen araçlar (en çok `derin`), sıralı aday satırları; GitHub deposu `sahip/ad`
    adıyla, değilse sayfasının adıyla. Dosya yoksa ya da bozuksa `Uygulanamaz`."""
    adaylar = []
    for depo, ad, adres, aciklama, yildiz, hub, bolum, lisans, _, sayi in _sorgula(
        ESLESEN + ARACLAR, sorgu, derin, yol
    ):
        aday = bos_aday(depo, f"https://github.com/{depo}") if depo else bos_aday(ad, adres)
        atif = [lisans] if str(lisans).startswith("CC-BY") else []
        adaylar.append(aday | {
            "metin": f"{ad} {aciklama} {bolum}", "aciklama": aciklama or "?",
            "kaynak": [_etiket(hub, bolum, yildiz, [f"{sayi} hub", *atif])],
            "katalogda": yildiz is not None, "hub_sayisi": sayi,
        })  # fmt: skip
    return adaylar


def maden_haritasi(
    sorgu: str, ilk: int = HARITA_ILK, yol: pathlib.Path | None = None
) -> list[dict[str, Any]]:
    """İhtiyaca en ilgili hub ve bölümler (en çok `ilk`): ad ("hub › bölüm"), adres, eşleşen satır
    sayısı, en iyi eşleşen satırın adı, lisans (atıf için). Dosya yoksa ya da bozuksa
    `Uygulanamaz`."""
    return [
        {"ad": f"{hub} › {bolum}" if bolum else hub, "adres": adres, "eslesen": sayi,
         "ornek": ornek, "lisans": lisans or ""}
        for hub, bolum, adres, lisans, sayi, ornek, _ in _sorgula(ESLESEN + HARITA, sorgu, ilk, yol)
    ]  # fmt: skip


def komsular(
    arac: str, ilk: int = KOMSU_ILK, yol: pathlib.Path | None = None
) -> list[dict[str, Any]]:
    """Aracın (`sahip/ad` ya da adres) aynı hub'ın dar bölümlerindeki (`DAR` araçlı) komşuları,
    birlikte geçtikleri bağımsız bölüm sayısına göre (kopya liste kümesi tek sayılır; I-397).
    Dosya yoksa ya da bozuksa `Uygulanamaz`."""
    anahtar_ = ko.anahtar(arac) if "://" in arac else arac.strip().lower()
    with _baglan(yol) as b:
        satirlar = b.execute(KOMSULAR, (anahtar_, *DAR, anahtar_, ilk)).fetchall()
    return [{"ad": depo or ad, "adres": adres, "bolum_sayisi": c}
            for _, ad, adres, depo, c in satirlar]  # fmt: skip


def kanal() -> list[dict[str, str]]:
    """`once_var_mi`'ye eklenecek kaynak: yalnız `LONCA_KAYNAK_DIZINI=1` iken (varsayılan
    kapalı; kapalıyken ürün main ile aynı)."""
    acik = os.environ.get("LONCA_KAYNAK_DIZINI") == "1"
    return [{"ad": "kaynak-dizini", "tarama": "kaynak-dizini"}] if acik else []


def kanal_ara(sorgu: str) -> list[Aday]:
    """Ürün kanalı: ilk `KANAL_AZAMI` aday (her GitHub adayı canlı doğrulamaya gider)."""
    return aday_listesi(sorgu, KANAL_AZAMI)
