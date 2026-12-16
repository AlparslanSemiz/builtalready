"""Yerel katalogu üretir (`omurga/kesif/katalog.py` okur). Kaynak: OSSInsight (PingCAP) GitHub depo
dökümü, Hugging Face `ossinsight/github-repos` (ODC-BY, atıf: "OSSInsight (PingCAP)"; 2026-10-22'de
dondu, bir kez üretilir). Tek komut (DuckDB yalnız bu komutta; kilitli bağımlılığa girmez):
`uv run --with 'duckdb==2.0.1' python -m omurga katalog-kur [--esik 50]`. Ağ erişimi
`omurga.ag` dışındadır: DuckDB `INSTALL httpfs` ile uzantısını kendi deposundan indirir ve HF'yi
kendi istemcisiyle okur (yalnız bu el komutunda; Keşifçi'nin aramasında ağ yok). Adımlar: (1) 29
Parquet dosyası uzaktan süzülür (yıldız ≥ eşik, fork ve silinmiş değil; yalnız gereken sütunlar),
ara dizinde dosya başına sonuç; var olan atlanır (yarıda kalan koşu sürer). HF anonim hız sınırına
uyulur: dosya başına `BEKLEME` sn, 429'da `GERI_CEKILME` sn (≈ 30 dk); (2) konular tek dosyadan
birleşir; (3) Homebrew anlatımı önbellekteki dizinden (`paketler`) depo adıyla bağlanır; (4)
SQLite FTS5 (porter) geçici dosyaya yazılır, bitince yerine konur.
Taze katalog (`taze`, `omurga taze-kur`; deney t12): donmuş katalogda olmayan, yıldızı ≥ 10 depolar
(2026-10-22'den sonra doğan ya da büyüyen küçük araçlar) aynı şemada `katalog.taze_yolu`'na. Kaynak
ClickHouse'un herkese açık salt okur oyun alanı (`play`, anahtarsız) `github_repos_history`
tablosu: GitHub depo üst verisinin zamanlı görüntüleri (2024-06'dan); her deponun son görüntüsü.
`omurga.ag` üzerinden, ad karmasıyla `TAZE_PARCA` parça gzip TSV (≈ 1 dk, ≈ 110 MB); haftalık tam
yeniden üretim (artımlı değil; `meta.son_goruntu` kaynağın tazeliğini söyler)."""

import argparse
import contextlib
import pathlib
import re
import sqlite3
import time
import urllib.parse
import zlib
from collections.abc import Collection, Iterable, Iterator
from datetime import UTC, datetime
from typing import Any

from omurga.kesif import katalog as kc
from omurga.kesif import paketler as kp
from omurga.kesif._dis import Taranamadi, getir_bayt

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


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: süz, birleştir, yaz."""
    ayr = argparse.ArgumentParser(prog="omurga katalog-kur", description="Yerel katalogu üretir.")
    ayr.add_argument("--esik", type=int, default=50, help="en az yıldız")
    ayr.add_argument("--cikis", type=pathlib.Path, default=kc.katalog_yolu())
    arg = ayr.parse_args(argv)
    ara = arg.cikis.parent / "suz"
    baglanti, hata = baglan()
    suz(baglanti, ara, arg.esik, hata)
    brew, _ = kp.brew_dizini()
    meta = {"kaynak": kc.ATIF, "adres": DOKUM, "esik": str(arg.esik)}
    meta["tarih"] = datetime.now(UTC).date().isoformat()
    sayi = yaz(arg.cikis, _oku(baglanti, ara), brew_eslemesi(brew), meta)
    print(f"{arg.cikis}: {sayi} depo")


TAZE_ADRES = "https://play.clickhouse.com/?user=play&enable_http_compression=1&query="
TAZE_ESIK, TAZE_PARCA, TAZE_AZAMI, TAZE_ACIK = 10, 8, 64 << 20, 256 << 20  # … sıkışık, açık bayt
TAZE_SORGU = (  # eşik ve parça koddan (int); TSVRaw kaçışsız: sekme ve satır sonu metinden atılır
    "SELECT full_name, substring(replaceRegexpAll(d, '[\t\n\r]', ' '), 1, 300), "
    "replaceRegexpAll(arrayStringConcat(k, ' '), '[\t\n\r]', ' '), y, l, dil, toString(p), "
    "toUInt8(a), toString(z) FROM (SELECT full_name, argMax(description, time) d, "
    "argMax(topics, time) k, argMax(stargazers_count, time) y, argMax(license_key, time) l, "
    "argMax(language, time) dil, toDate(argMax(pushed_at, time)) p, argMax(archived, time) a, "
    "argMax(fork, time) f, max(time) z FROM github_repos_history "
    "WHERE cityHash64(full_name) % {parca_sayisi} = {parca} GROUP BY full_name) "
    "WHERE y >= {esik} AND NOT f FORMAT TSVRaw"
)


def taze_satirlari(metin: str, katalogda: Collection[str], meta: dict[str, str]) -> Iterator[tuple]:
    """TSV satırlarından katalog satırı (ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv);
    katalogda olan ve biçim dışı satır atlanır; en geç görüntü zamanı `meta["son_goruntu"]`'ne
    (`yaz` meta'yı satırlardan sonra yazar)."""
    for alan in (satir.split("\t") for satir in metin.splitlines()):
        if len(alan) != 9 or not alan[3].isdigit() or alan[0].lower() in katalogda:
            continue
        ad, aciklama, konular, yildiz, lisans, dil, itme, arsiv, zaman = alan
        meta["son_goruntu"] = max(meta.get("son_goruntu", ""), zaman)
        yield ad, aciklama, konular, int(yildiz), lisans, dil, itme, arsiv == "1"


def _taze_parca(parca: int, esik: int) -> str:
    """Bir parçanın TSV gövdesi (gzip açılmış)."""
    sorgu = TAZE_SORGU.format(parca_sayisi=TAZE_PARCA, parca=int(parca), esik=int(esik))
    govde = getir_bayt(TAZE_ADRES + urllib.parse.quote(sorgu), {"Accept-Encoding": "gzip"},
                       TAZE_AZAMI)  # fmt: skip
    if govde[:2] == b"\x1f\x8b":
        acici = zlib.decompressobj(
            wbits=31
        )  # gzip; sınırlı açar (sıkıştırma bombası belleği yemez)
        govde = acici.decompress(govde, TAZE_ACIK)
        if acici.unconsumed_tail:
            raise Taranamadi(f"taze katalog parçası açılınca {TAZE_ACIK >> 20} MB'ı geçiyor")
    return govde.decode("utf-8", "replace")


def taze(argv: list[str] | None = None) -> None:
    """Komut satırı (`omurga taze-kur`): parçaları indirir, katalogda olmayanları yazar."""
    ayr = argparse.ArgumentParser(prog="omurga taze-kur", description="Taze katalogu üretir.")
    ayr.add_argument("--esik", type=int, default=TAZE_ESIK, help="en az yıldız")
    ayr.add_argument("--cikis", type=pathlib.Path, default=kc.taze_yolu())
    arg = ayr.parse_args(argv)
    katalogda = kc.adlar()
    meta = {"kaynak": kc.TAZE_ATIF, "adres": TAZE_ADRES, "esik": str(arg.esik)}
    meta["tarih"] = datetime.now(UTC).date().isoformat()
    satirlar = (
        s
        for p in range(TAZE_PARCA)
        for s in taze_satirlari(_taze_parca(p, arg.esik), katalogda, meta)
    )
    sayi = yaz(arg.cikis, ((i, *s) for i, s in enumerate(satirlar, 1)), {}, meta)
    print(f"{arg.cikis}: {sayi} depo (kaynağın son görüntüsü {meta.get('son_goruntu', '?')})")


if __name__ == "__main__":
    main()
