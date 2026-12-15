"""Yerel katalogu üretir (`omurga/kesif_katalog.py` okur). Kaynak: OSSInsight (PingCAP) GitHub depo
dökümü, Hugging Face `ossinsight/github-repos` (ODC-BY, atıf: "OSSInsight (PingCAP)"; 2026-10-22'de
dondu, bir kez üretilir). Tek komut (DuckDB yalnız bu komutta; kilitli bağımlılığa girmez): `uv run
--with 'duckdb==2.0.1' python -m omurga.kesif_katalog_kur [--esik 50]`; gömme indeksi ayrı adım: `uv
run --group kesif python -m omurga.kesif_katalog_kur --gomme` (`kesif_gomme`). Ağ erişimi
`omurga.ag` dışındadır: DuckDB `INSTALL httpfs` ile uzantısını kendi deposundan indirir ve HF'yi
kendi istemcisiyle okur (yalnız bu el komutunda; Keşifçi'nin aramasında ağ yok). Adımlar: (1) 29
Parquet dosyası uzaktan süzülür (yıldız ≥ eşik, fork ve silinmiş değil; yalnız gereken sütunlar),
ara dizinde dosya başına sonuç; var olan atlanır (yarıda kalan koşu sürer). HF anonim hız sınırına
uyulur: dosya başına `BEKLEME` sn, 429'da `GERI_CEKILME` sn (≈ 30 dk); (2) konular tek dosyadan
birleşir; (3) Homebrew anlatımı önbellekteki dizinden (`kesif_paketler`) depo adıyla bağlanır; (4)
SQLite FTS5 (porter) geçici dosyaya yazılır, bitince yerine konur."""

import argparse
import contextlib
import pathlib
import re
import sqlite3
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from typing import Any

from omurga import kesif_gomme, kesif_katalog, kesif_paketler

DOKUM = "hf://datasets/ossinsight/github-repos"
DOSYA_SAYISI, BEKLEME, GERI_CEKILME, DENEME = 29, 45, 120, 4
uyu = time.sleep  # sınamada sahtesi konur
PARCA = 50_000
SUZ = (  # eşik ve adres koddan gelir (kullanıcı metni yok); DuckDB tablo işlevinde parametre yok
    "COPY (SELECT repo_id, repo_name, description, primary_language AS dil, license AS lisans, "
    "stars, is_archived AS arsivli, pushed_at "
    "FROM read_parquet('{adres}') "
    "WHERE stars >= {esik} AND NOT coalesce(is_fork, false) AND NOT coalesce(is_deleted, false)) "
    "TO '{hedef}' (FORMAT parquet)"
)
OKU = (  # konular yalnız süzülen depolar için toplanır (SEMI JOIN): 71 M satırın küçük bir parçası
    "WITH r AS (SELECT * FROM read_parquet('{suz}/*.parquet', union_by_name=true)), "
    "k AS (SELECT t.repo_id, string_agg(t.topic, ' ' ORDER BY t.topic) AS konular "
    "FROM read_parquet('{konu}') t SEMI JOIN r USING (repo_id) GROUP BY 1) "
    "SELECT r.repo_id, r.repo_name, r.description, k.konular, r.stars, r.lisans, r.dil, "
    "CAST(r.pushed_at AS VARCHAR), r.arsivli FROM r LEFT JOIN k USING (repo_id)"
)
SEMA = """
CREATE TABLE repo(id INTEGER PRIMARY KEY, ad TEXT, aciklama TEXT, konular TEXT, brew TEXT,
  yildiz INT, lisans TEXT, dil TEXT, pushed_at TEXT, arsivli INT);
CREATE VIRTUAL TABLE ara USING fts5(ad, aciklama, konular, brew, tokenize='porter unicode61');
CREATE TABLE meta(anahtar TEXT PRIMARY KEY, deger TEXT);
"""


def baglan() -> tuple[Any, type[Exception]]:
    """DuckDB bağlantısı (httpfs, 1,5 GB bellek, 4 iş parçacığı) ve hata türü."""
    import duckdb  # type: ignore[import-not-found]  # noqa: PLC0415  # yalnız `uv run --with duckdb==…`

    baglanti = duckdb.connect()
    baglanti.execute("INSTALL httpfs; LOAD httpfs; SET memory_limit='1500MB'; SET threads=4;")
    return baglanti, duckdb.Error


def suz(baglanti: Any, ara: pathlib.Path, esik: int, hata: type[Exception]) -> None:
    """Döküm dosyalarını tek tek süzer (`ara`/<i>.parquet); var olan atlanır."""
    ara.mkdir(parents=True, exist_ok=True)
    for i in range(DOSYA_SAYISI):
        hedef = ara / f"{i}.parquet"
        if not hedef.exists():
            adres = f"{DOKUM}/github_repos/github_repos-{i}.parquet"
            gecici = hedef.with_suffix(".tmp")
            _dene(baglanti, SUZ.format(adres=adres, esik=int(esik), hedef=gecici), hata)
            gecici.replace(hedef)
            uyu(BEKLEME)


def _dene(baglanti: Any, sorgu: str, hata: type[Exception]) -> None:
    """Sorguyu koşar; HF hız sınırında (429) `GERI_CEKILME` sn bekler, en çok `DENEME` kez."""
    for deneme in range(DENEME):
        try:
            baglanti.execute(sorgu)
            return
        except hata as h:
            if "429" not in str(h) or deneme == DENEME - 1:
                raise
            uyu(GERI_CEKILME)


def ad_metni(ad: str) -> str:
    """Aranacak ad: "sahip depo" ve camelCase bölünmüşü (RepoSniffer → Repo Sniffer)."""
    duz = re.sub(r"[/_.-]", " ", ad)
    bolunmus = re.sub(r"([a-z])([A-Z])", r"\1 \2", duz)
    return duz if bolunmus == duz else f"{duz} {bolunmus}"


def brew_eslemesi(kayitlar: Iterable[list]) -> dict[str, str]:
    """Homebrew kayıtlarından (ad, açıklama, depo, kurulum, tür) depo adı (küçük harf) → anlatım."""
    eslesme: dict[str, str] = {}
    for ad, aciklama, depo, *_ in kayitlar:
        if depo:
            anahtar = depo.lower()
            eslesme[anahtar] = f"{eslesme.get(anahtar, '')} {ad.split()[0]} {aciklama}".strip()
    return eslesme


def yaz(db: pathlib.Path, satirlar: Iterable[tuple], brew: dict[str, str], meta: dict) -> int:
    """Satırları (id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv) FTS5 dosyasına yazar;
    geçici dosya bitince `db`'nin yerine geçer. Yazılan satır sayısı."""
    gecici = db.with_suffix(".tmp")
    gecici.unlink(missing_ok=True)
    db.parent.mkdir(parents=True, exist_ok=True)
    sayi = 0
    with contextlib.closing(sqlite3.connect(gecici)) as s:
        s.executescript(SEMA)
        for parca in _parcalar(satirlar):
            repo = [
                (i, ad, ac, ko, brew.get(ad.lower()), *kalan) for i, ad, ac, ko, *kalan in parca
            ]
            s.executemany("INSERT INTO repo VALUES (?,?,?,?,?,?,?,?,?,?)", repo)
            s.executemany(
                "INSERT INTO ara(rowid, ad, aciklama, konular, brew) VALUES (?,?,?,?,?)",
                [(r[0], ad_metni(r[1]), r[2] or "", r[3] or "", r[4] or "") for r in repo],
            )
            sayi += len(parca)
        s.executemany("INSERT INTO meta VALUES (?, ?)", sorted(meta.items()))
        s.commit()
        s.execute("INSERT INTO ara(ara) VALUES('optimize')")
        s.commit()
    gecici.replace(db)
    return sayi


def _parcalar(satirlar: Iterable[tuple]) -> Iterator[list[tuple]]:
    parca: list[tuple] = []
    for satir in satirlar:
        parca.append(satir)
        if len(parca) == PARCA:
            yield parca
            parca = []
    if parca:
        yield parca


def _oku(baglanti: Any, ara: pathlib.Path) -> Iterator[tuple]:
    imlec = baglanti.execute(OKU.format(suz=ara, konu=f"{DOKUM}/github_repo_topics/*.parquet"))
    while parca := imlec.fetchmany(PARCA):
        yield from parca


def gomme_kur(
    katalog: pathlib.Path, dizin: pathlib.Path, kodla: kesif_gomme.Kodla | None = None
) -> int:
    """Ayrı adım (DuckDB'siz, isteğe bağlı `kesif` grubu): katalogun yıldız ≥ `kesif_gomme.ESIK`
    satırlarını gömer (`kesif_gomme.indeks_yaz`), katalogun parmak iziyle; CPU'da ≈ 18 dk."""
    satirlar = kesif_katalog.gomme_satirlari(kesif_gomme.ESIK, katalog)
    kodla = kodla or kesif_gomme.kodlayici(dizin)
    iz = kesif_katalog.parmak_izi(katalog)
    return kesif_gomme.indeks_yaz(dizin, satirlar, kodla, iz)


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: süz, birleştir, yaz."""
    ayr = argparse.ArgumentParser(prog="kesif_katalog_kur", description="Yerel katalogu üretir.")
    ayr.add_argument("--esik", type=int, default=50, help="en az yıldız")
    ayr.add_argument("--cikis", type=pathlib.Path, default=kesif_katalog.katalog_yolu())
    ayr.add_argument("--gomme", action="store_true", help="var olan katalogdan gömme indeksi kur")
    arg = ayr.parse_args(argv)
    if arg.gomme:
        print(f"{gomme_kur(arg.cikis, kesif_gomme.gomme_yolu(arg.cikis))} depo gömüldü")
        return
    ara = arg.cikis.parent / "suz"
    baglanti, hata = baglan()
    suz(baglanti, ara, arg.esik, hata)
    brew, _ = kesif_paketler.brew_dizini()
    meta = {"kaynak": kesif_katalog.ATIF, "adres": DOKUM, "esik": str(arg.esik)}
    meta["tarih"] = datetime.now(UTC).date().isoformat()
    sayi = yaz(arg.cikis, _oku(baglanti, ara), brew_eslemesi(brew), meta)
    print(f"{arg.cikis}: {sayi} depo")


if __name__ == "__main__":
    main()
