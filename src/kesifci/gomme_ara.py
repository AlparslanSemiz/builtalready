"""Gömme araması (`omurga gomme-ara`; derin kipte `gomme.tara` ayrı süreçte koşar): dizin ve model
yalnız bu süreçte yüklenir (≈ 0,9 GB), iş bitince bellek geri verilir; `once-var-mi` numpy ya da
fastembed yüklemez. Sorgu kaba taramadır: kosinüs + `BETA`·log10(yıldız + 10). Çıktı katalog satır
numaraları (JSON). Paket isteğe bağlı gruptadır (`uv sync --group gomme`); paket ya da dizin yoksa
neden stderr'e, çıkış 1."""

import argparse
import functools
import json
import pathlib
import sys
from collections.abc import Callable
from typing import Any

import numpy as np

from omurga.kesif import gomme
from omurga.kesif._dis import Uygulanamaz

try:  # isteğe bağlı grup
    import fastembed
except ImportError:
    fastembed = None

MODEL = "BAAI/bge-small-en-v1.5"
ONEK = "Represent this sentence for searching relevant passages: "
BETA, PARCA = 0.03, 50_000
Kodla = Callable[[list[str]], Any]  # metinler → (n, boyut) birim vektörler


@functools.cache
def kodlayici() -> Kodla:
    """fastembed kodlayıcısı; paket yoksa `Uygulanamaz`."""
    if fastembed is None:
        raise Uygulanamaz("gömme paketi kurulu değil (uv sync --group gomme)")
    gomucu = fastembed.TextEmbedding(MODEL, cache_dir=str(gomme.gomme_yolu() / "model"), threads=4)

    def kodla(metinler: list[str]) -> Any:
        v = np.stack(list(gomucu.embed(metinler, batch_size=64))).astype(np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    return kodla


@functools.cache
def dizin(yol: pathlib.Path) -> tuple[list[Any], Any, Any]:
    """(vektör parçaları, katalog satır no, log10(yıldız + 10)); parça yoksa `Uygulanamaz`."""
    parcalar = sorted(yol.glob("p-[0-9]*.npz"))
    if not parcalar:
        raise Uygulanamaz(f"gömme dizini bu makinede yok ({yol}; kur: omurga gomme-kur)")
    yuklu = [np.load(p) for p in parcalar]
    idler = np.concatenate([z["id"] for z in yuklu])
    yildiz = np.concatenate([z["yildiz"] for z in yuklu]).astype(np.float32)
    return [z["vek"] for z in yuklu], idler, np.log10(yildiz + 10)


def ara(sorgu: str, azami: int, kodla: Kodla | None = None) -> list[int]:
    """Puanı en yüksek `azami` katalog satırının no'su, puan sırasıyla."""
    vek, idler, logy = dizin(gomme.gomme_yolu())
    q = (kodla or kodlayici())([ONEK + sorgu])[0]
    puan = np.concatenate([v[b : b + PARCA].astype(np.float32) @ q for v in vek
                           for b in range(0, len(v), PARCA)]) + BETA * logy  # fmt: skip
    en = np.argsort(-puan)[:azami]
    return [int(idler[i]) for i in en]


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: sorgunun en yakın katalog satırları."""
    ayr = argparse.ArgumentParser(prog="omurga gomme-ara", description="Gömme araması (iç komut).")
    ayr.add_argument("sorgu")
    ayr.add_argument("--azami", type=int, default=35)
    arg = ayr.parse_args(argv)
    try:
        print(json.dumps(ara(arg.sorgu, arg.azami)))
    except Uygulanamaz as hata:
        sys.exit(str(hata))
