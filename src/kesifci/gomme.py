"""Gömme kanalı (deney t12, I-409): yalnız `--derin`'de, isteğe bağlı. Katalogun (yıldız ≥ 50,
tarifliler) `bge-small-en` gömmeleri `gomme_yolu()` altında parça dosyalarında (`p-NNNN.npz`:
`vek` float16 birim, `id` katalog satırı, `yildiz`); üretimi `gomme_kur`. Sorgu kaba taramadır:
kosinüs + `BETA`·log10(yıldız + 10). Bağımlılık isteğe bağlı, kilitli bağımlılığa girmez
(`uv run --with 'fastembed==0.10.0'`); dizin yoksa kanal kapalı (`acik`, sonuç gömmesizle
aynı), dizin varken paket ya da model yoksa `Uygulanamaz` (çağıran nedeni yazar, sessiz
atlanmaz). Bellek: dizin ≈ 650 MB, süreçte bir kez yüklenir. Az bilinen sette hakem havuzuna
D'de 7 → 11 doğru cevap (40 satır), doğrulama setinin C katmanında 11 → 13; A, B ve E'de
değişmedi."""

import contextlib
import functools
import pathlib
import sqlite3
from collections.abc import Callable
from typing import Any, cast

from omurga.kesif import katalog as kc
from omurga.kesif._dis import Uygulanamaz

try:  # isteğe bağlı (`uv run --with 'fastembed==0.10.0'`): yoksa kanal uygulanamaz
    import fastembed
except ImportError:
    fastembed = None
try:  # numpy de kilitli çalışma bağımlılığı değil (fastembed getirir): yoksa kanal uygulanamaz
    import numpy as np
except ImportError:
    np = cast("Any", None)

MODEL = "BAAI/bge-small-en-v1.5"
ONEK = "Represent this sentence for searching relevant passages: "
BETA, PARCA = 0.03, 50_000
Kodla = Callable[[list[str]], Any]  # metinler → (n, boyut) birim vektörler


def gomme_yolu() -> pathlib.Path:
    """Dizin: katalogun yanında `gomme-en/` (model dosyası da içinde, `model/`)."""
    return kc.katalog_yolu().parent / "gomme-en"


def acik() -> bool:
    """Gömme dizini bu makinede var mı (parça dosyası): yoksa kanal hiç açılmaz, sonuç gömmesizle
    aynı; varken paket ya da model eksikse `Uygulanamaz` (nedeni yazılır)."""
    return any(gomme_yolu().glob("p-[0-9]*.npz"))


@functools.cache
def kodlayici() -> Kodla:
    """fastembed kodlayıcısı; paket yoksa `Uygulanamaz`."""
    if fastembed is None:
        raise Uygulanamaz("gömme paketi kurulu değil (uv run --with fastembed==0.10.0)")
    gomucu = fastembed.TextEmbedding(MODEL, cache_dir=str(gomme_yolu() / "model"), threads=4)

    def kodla(metinler: list[str]) -> Any:
        v = np.stack(list(gomucu.embed(metinler, batch_size=64))).astype(np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    return kodla


@functools.cache
def dizin(yol: pathlib.Path) -> tuple[list[Any], Any, Any]:
    """(vektör parçaları, katalog satır no, log10(yıldız + 10)); parça yoksa `Uygulanamaz`."""
    parcalar = sorted(yol.glob("p-[0-9]*.npz"))
    if np is None:
        raise Uygulanamaz("gömme paketi kurulu değil (uv run --with fastembed==0.10.0)")
    if not parcalar:
        raise Uygulanamaz(f"gömme dizini bu makinede yok ({yol}; kur: omurga gomme-kur)")
    yuklu = [np.load(p) for p in parcalar]
    idler = np.concatenate([z["id"] for z in yuklu])
    yildiz = np.concatenate([z["yildiz"] for z in yuklu]).astype(np.float32)
    return [z["vek"] for z in yuklu], idler, np.log10(yildiz + 10)


def ara(sorgu: str, azami: int, kodla: Kodla | None = None) -> list[int]:
    """Puanı en yüksek `azami` katalog satırının no'su, puan sırasıyla."""
    vek, idler, logy = dizin(gomme_yolu())
    q = (kodla or kodlayici())([ONEK + sorgu])[0]
    puan = np.concatenate([v[b : b + PARCA].astype(np.float32) @ q for v in vek
                           for b in range(0, len(v), PARCA)]) + BETA * logy  # fmt: skip
    en = np.argsort(-puan)[:azami]
    return [int(idler[i]) for i in en]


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
