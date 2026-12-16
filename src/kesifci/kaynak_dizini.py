"""Kaynak dizini (I-408): insanların araç topladığı derlemelerin (awesome listeleri, CNCF landscape,
GitHub Explore, fmhy'nin yazılım sayfaları, Stack Exchange softwarerecs; kayıt `hublar.toml`)
satırları yerel SQLite FTS5 dosyasında. Ortak şema: hub, bölüm yolu ve adresi, ad, adres,
açıklama; GitHub deposuysa `depo`, katalogdaysa `yildiz` (yoksa "katalogda yok"). Katalog dışı ve
GitHub dışı araç da kalır. Aracın kaç bağımsız hub'da geçtiği `arac` tablosunda ("N listede":
kalite sinyali, hakeme gitmez). Adresi bölüm adresiyle aynı satır (konu sayfası, soru) araç
değil maden adresidir. Ürüne varsayılan açık, hiçbir şeyi bozmadan (`acik`; `LONCA_KAYNAK_DIZINI=0`
kapatır, dosya yoksa davranış dizinsizle aynı): `yuvala` (listede olmayan ilk iki aday ilk 10'un
son yerlerine, ilk 3'e dokunmaz; canlı doğrulanır), `komsu_ekle` (hakemli ya da derin koşuda
öndekilerin komşuları hakem havuzuna), `maden_haritasi` (web üreticisine "önce şu sayfalara
bak", `web.py`). Graf yok: FTS5 ve düz SQL. Dosya depo dışında: `LONCA_KAYNAK_DOSYA` ya da
`~/.cache/lonca/kaynak-dizini/dizin.db`; üretimi `kaynak_kur`. Salt okur, sorgu parametreli,
terimler tırnaklı FTS5 dizgesi (`katalog.fts_ifadesi`)."""

import contextlib
import json
import os
import pathlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, NamedTuple

from omurga.kesif import kaynak_okur as ko
from omurga.kesif import kaynaklari as kk
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.katalog import fts_ifadesi
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.temel import Aday, bos_aday, depo_mu
from omurga.kesif.tarif import github_adi

DERIN, HARITA_ILK, KOMSU_ILK = 50, 5, 10
YUVA, ILK, DOGRULANACAK = 2, 10, 6  # yuva adayı, yuvaların bittiği sıra, canlı bakılan aday
KOMSU_ONDE, KOMSU_BASI = 2, 3  # komşusu alınan öndeki aday, aday başına komşu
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
# FTS5 yardımcı işlevi (bm25) toplamda kullanılamaz: önce satır puanları (`e`), sonra toplam.
# Bölüm adı yarım ağırlıkta: bölümdeki her satırda aynıdır, aracın kendi sözü değildir
ESLESEN = (
    "WITH e AS MATERIALIZED (SELECT s.*, h.lisans, h.adres AS hub_adres, "
    "bm25(ara, 1.0, 1.0, 0.5) AS p FROM ara "
    "JOIN tam s ON s.id = ara.rowid JOIN hub h ON h.ad = s.hub WHERE ara MATCH ?) "
)
# Araç başına EN İYİ satır (toplam değil: çok listede geçen ünlü araç ve gürültü liste her sorguda
# öne geçiyordu; geliştirme setinde kısa ilk 10: 10 → 16/20) × log yıldız × log bağımsız hub.
# SQLite `min` ile seçilen satırın öteki sütunları da o satırdandır
ARACLAR = (
    "SELECT e.depo, e.ad, e.adres, e.aciklama, e.yildiz, e.hub, e.bolum_yolu, e.lisans, "
    "min(e.p), coalesce(a.hub_sayisi, 1) FROM e LEFT JOIN arac a ON a.anahtar = e.anahtar "
    "WHERE e.adres != e.bolum_adres GROUP BY e.anahtar "
    "ORDER BY min(e.p) * log10(coalesce(e.yildiz, 0) + 10) * log10(coalesce(a.hub_sayisi, 1) + 9) "
    "LIMIT ?"
)
HARITA = (  # bölüm başına: eşleşen satır puanları toplamı / √bölüm boyu (dev bölüm bastırmaz);
    # kopya liste kümesinden bölüm bir kez; yalnız https ve hub'ın kayıtlı adresiyle başlayan adres
    "SELECT e.hub, e.bolum_yolu, e.bolum_adres, e.lisans, count(*), e.ad, min(e.p) FROM e "
    "LEFT JOIN hub_kume k ON k.hub = e.hub WHERE e.bolum_adres LIKE 'https://%' "
    "AND substr(e.bolum_adres, 1, length(e.hub_adres)) = e.hub_adres "
    "GROUP BY coalesce(k.kume, e.hub), e.bolum_yolu "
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

LISTEDE = "SELECT anahtar, hub_sayisi FROM arac WHERE anahtar IN (SELECT value FROM json_each(?))"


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
    """Aday kaynağı: hub › bölüm, (liste sayısı, katalogda yoksa işaret, CC BY lisansında atıf)."""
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
            "kaynak": [_etiket(hub, bolum, yildiz, [f"{sayi} listede", *atif])],
            "katalogda": yildiz is not None, "listede": sayi,
        })  # fmt: skip
    return adaylar


def maden_haritasi(
    sorgu: str, ilk: int = HARITA_ILK, yol: pathlib.Path | None = None
) -> list[dict[str, Any]]:
    """İhtiyaca en ilgili hub ve bölümler (en çok `ilk`): ad ("hub › bölüm"), adres, eşleşen satır
    sayısı, bir eşleşen satırın adı, lisans (atıf için). Yalnız https ve hub'ın kayıtlı adresiyle
    başlayan bölüm adresi (dizin kendi kurduğu adresi verir). Dosya yoksa ya da bozuksa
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
    anahtar_ = _anahtar(arac)
    with _baglan(yol) as b:
        satirlar = b.execute(KOMSULAR, (anahtar_, *DAR, anahtar_, ilk)).fetchall()
    return [{"ad": depo or ad, "adres": adres, "bolum_sayisi": c, "depo": depo}
            for _, ad, adres, depo, c in satirlar]  # fmt: skip


def _anahtar(arac: str) -> str:
    """Dizindeki araç kimliği: adresse `kaynak_okur.anahtar`, `sahip/ad` ise küçük harf."""
    return ko.anahtar(arac) if "://" in arac else arac.strip().lower()


def acik() -> bool:
    """Dizin ürüne katılır mı: varsayılan açık, `LONCA_KAYNAK_DIZINI=0` kapatır; dosya yoksa
    kapalı (hata yok, davranış dizinsizle aynı)."""
    return os.environ.get("LONCA_KAYNAK_DIZINI") != "0" and dizin_yolu().is_file()


def liste_sayilari(adaylar: list[Aday], yol: pathlib.Path | None = None) -> None:
    """Her adaya dizinde kaç bağımsız listede geçtiği (`listede`; yalnız gösterim, sıra ve hakem
    görmez). Dosya yoksa ya da bozuksa `Uygulanamaz`."""
    anahtarlar = {_anahtar(a["ad"] if depo_mu(a["ad"]) else a["link"]): a for a in adaylar}
    with _baglan(yol) as b:
        for anahtar_, sayi in b.execute(LISTEDE, (json.dumps(list(anahtarlar)),)):
            anahtarlar[anahtar_]["listede"] = sayi


def dogrula(adaylar: list[Aday], sonuc: dict[str, Any]) -> list[Aday]:
    """Dizin adayının sorgu anında canlı doğrulaması, ürünün kuralıyla (`zengin.zenginlestir`):
    GitHub'da 404 dönen düşer (`bulunamayan`), arşivli kalır ve kalite notu alır; GitHub dışı ya da
    okunamayan adayın kaynağında "doğrulanmadı"."""
    sozluk = {a["ad"].lower(): a for a in adaylar}
    yok = zg.zenginlestir(sozluk, sonuc["taranamadi"])
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *yok})
    for a in sozluk.values():
        if not isinstance(a["yildiz"], int):
            a["kaynak"].append("doğrulanmadı")
    return list(sozluk.values())


def yuvala(sonuc: dict[str, Any], sorgu: str) -> None:
    """Yuva kipi: dizinin listede olmayan ilk `YUVA` doğrulanmış adayı ilk `ILK`'in son yerlerine
    (liste kısaysa sonuna); öndeki sıra ve ilk 3 değişmez. Her adaya "N listede". Kapalıyken
    (`acik`) hiçbir şey yapmaz; dosya bozuksa `uygulanamaz` notu, sonuç tam."""
    if not acik():
        return
    try:
        var = {a["ad"].lower() for a in sonuc["adaylar"]}
        yeni = [a for a in aday_listesi(sorgu) if a["ad"].lower() not in var][:DOGRULANACAK]
        secilen = dogrula(yeni, sonuc)[:YUVA]
        yer = min(len(sonuc["adaylar"]), ILK - len(secilen))
        sonuc["adaylar"][yer:yer] = secilen
        liste_sayilari(sonuc["adaylar"])
    except Uygulanamaz as hata:
        sonuc.setdefault("uygulanamaz", {})["kaynak-dizini"] = str(hata)[:120]
        return
    sonuc["bakilan_kaynaklar"].append("kaynak-dizini")


def komsu_ekle(sonuc: dict[str, Any]) -> None:
    """Hakemli ya da derin koşu: öndeki ilk `KOMSU_ONDE` adayın dizindeki en çok `KOMSU_BASI`
    GitHub komşusu (listede olmayan, GitHub'da doğrulanan) listenin sonuna ve hakem havuzuna
    (`dizin_komsu`: hakem bu adları da yargılar). Kapalıyken ya da dosya bozuksa hiçbir şey."""
    if not acik():
        return
    var, eklenen = {a["ad"].lower() for a in sonuc["adaylar"]}, []
    try:
        for onde in sonuc["adaylar"][:KOMSU_ONDE]:
            kimlik = onde["ad"] if depo_mu(onde["ad"]) else onde["link"]
            depolar = [k["depo"] for k in komsular(kimlik) if k["depo"] and k["depo"] not in var]
            for depo in depolar[:KOMSU_BASI]:
                var.add(depo)
                eklenen.append(bos_aday(depo, f"https://github.com/{depo}")
                               | {"kaynak": [f"dizin komşusu: {onde['ad']}"[:90]]})  # fmt: skip
    except Uygulanamaz:
        return
    dogrulanan = [a for a in dogrula(eklenen, sonuc) if isinstance(a["yildiz"], int)]
    sonuc["adaylar"] += dogrulanan
    sonuc["dizin_komsu"] = [a["ad"] for a in dogrulanan]


def ekle(sonuc: dict[str, Any], sorgu: str, komsu: bool) -> None:
    """Ürün kapısı (`once_var_mi.tara`): yuva (`yuvala`); hakemli ya da derin koşuda (`komsu`)
    öndekilerin komşuları (`komsu_ekle`)."""
    yuvala(sonuc, sorgu)
    if komsu:
        komsu_ekle(sonuc)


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
