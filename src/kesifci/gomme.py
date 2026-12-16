"""Gömme kanalı (deney t12, I-409): yalnız `--derin`'de, isteğe bağlı. Katalogun (yıldız ≥ 50,
tarifliler) `bge-small-en` gömmeleri `gomme_yolu()` altında parça dosyalarında (`p-NNNN.npz`:
`vek` float16 birim, `id` katalog satırı, `yildiz`); üretimi `gomme_kur`, araması ayrı süreçte
(`gomme_ara`). Dizin yoksa kanal kapalı (`acik`, sonuç gömmesizle aynı); dizin varken paket yoksa ya
da arama düşerse `Uygulanamaz` (çağıran nedeni yazar, sessiz atlanmaz). Az bilinen sette hakem
havuzuna D'de 7 → 11 doğru cevap (40 satır), doğrulama setinin C katmanında 11 → 13; A, B ve E'de
değişmedi."""

import contextlib
import pathlib
import sqlite3
import sys

from omurga.kesif import katalog as kc
from omurga.kesif._dis import Hata, Taranamadi, Uygulanamaz, ZamanAsimi, calistir, json_oku

SURE = 60  # arama süreci (sn): dizin ve model yükleme ≈ 3-5 sn


def gomme_yolu() -> pathlib.Path:
    """Dizin: katalogun yanında `gomme-en/` (model dosyası da içinde, `model/`)."""
    return kc.katalog_yolu().parent / "gomme-en"


def acik() -> bool:
    """Gömme dizini bu makinede var mı (parça dosyası): yoksa kanal hiç açılmaz, sonuç gömmesizle
    aynı; varken paket ya da model eksikse `Uygulanamaz` (nedeni yazılır)."""
    return any(gomme_yolu().glob("p-[0-9]*.npz"))


def ara(sorgu: str, azami: int) -> list[int]:
    """`gomme_ara`'nın ayrı süreçteki cevabı: katalog satır numaraları, puan sırasıyla."""
    komut = [sys.executable, "-m", "omurga", "gomme-ara", f"--azami={azami}", "--", sorgu]
    try:
        return [int(i) for i in json_oku(calistir(komut, zaman_asimi=SURE), tur=list)]
    except (Hata, ZamanAsimi, Taranamadi) as hata:
        neden = str(getattr(hata, "stderr", None) or "gömme araması cevap vermedi").splitlines()
        raise Uygulanamaz(neden[-1][:120]) from hata


SATIR = (  # katalog.katalog_adayi'nin beklediği sütunlar
    "SELECT ad, aciklama, konular, brew, yildiz, lisans, dil, pushed_at, arsivli FROM repo "
    "WHERE id = ?"
)


def katalog() -> sqlite3.Connection:
    """Katalog, salt okur (`katalog.katalog_yolu`); dosya yoksa `Uygulanamaz`."""
    yol = kc.katalog_yolu()
    if not yol.is_file():
        raise Uygulanamaz(f"katalog dosyası bu makinede yok ({yol})")
    return sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True)


def tara(sorgu: str, azami: int) -> list:
    """Kanal listesi: gömme aramasının ilk adayları, katalog satırlarından (sırayla)."""
    idler = ara(sorgu, azami)
    with contextlib.closing(katalog()) as b:
        satirlar = [s for i in idler for s in b.execute(SATIR, (i,)).fetchall()]
    adaylar = (kc.katalog_adayi(s, n) for n, s in enumerate(satirlar, 1))
    return [a for a in adaylar if a]
