"""Gömme dizini kurucusu (`uv run --group gomme python -m omurga gomme-kur`): katalogun
yıldızı ≥ eşik olup dizinde olmayan satırlarını (`gomme`) `PARCA`'lık parçalarla gömer; her parça
geçici dosyaya yazılıp yerine konur, yarıda kalan koşu kaldığı yerden sürer (sürdürülebilir).
Belge: ad, açıklama, konular, Homebrew anlatımı (en çok `HARF`). M1'de ≈ 50 sn/parça, ≈ 500 MB
bellek; model ilk kullanımda fastembed'in kendi istemcisiyle Hugging Face'ten iner (`omurga.ag`
dışında, yalnız bu el komutunda ve dizin kurulmuş makinede)."""

import argparse
import contextlib
import re
import time

import numpy as np

from omurga.kesif import gomme, gomme_ara

PARCA, HARF = 8192, 256
BELGELER = "SELECT id, ad, aciklama, konular, brew, yildiz FROM repo WHERE yildiz >= ? ORDER BY id"


def belge(ad: str, aciklama: str | None, konular: str | None, brew: str | None) -> str:
    """Gömülecek metin: ad (ayraçlar boşluk), açıklama, konular, Homebrew anlatımı."""
    parcalar = (re.sub(r"[/_\-.]", " ", ad), aciklama, (konular or "").replace("-", " "), brew)
    return " ".join(p for p in parcalar if p)[:HARF]


def eksikler(esik: int, var: set[int]) -> list[tuple]:
    """Dizinde olmayan, yıldızı ≥ `esik` katalog satırları (id sırasıyla)."""
    with contextlib.closing(gomme.katalog()) as b:
        return [r for r in b.execute(BELGELER, (esik,)) if r[0] not in var]


def main(argv: list[str] | None = None) -> None:
    """Komut satırı: eksik satırları parça parça gömer."""
    ayr = argparse.ArgumentParser(prog="omurga gomme-kur", description="Gömme dizinini kurar.")
    ayr.add_argument("--esik", type=int, default=50, help="en az yıldız")
    arg = ayr.parse_args(argv)
    dizin, bas = gomme.gomme_yolu(), time.monotonic()
    dizin.mkdir(parents=True, exist_ok=True)
    parcalar = sorted(dizin.glob("p-[0-9]*.npz"))
    var = {int(i) for p in parcalar for i in np.load(p)["id"]}
    satirlar, kodla = eksikler(arg.esik, var), gomme_ara.kodlayici()
    no = len(parcalar)
    for b in range(0, len(satirlar), PARCA):
        parca = satirlar[b : b + PARCA]
        vek = kodla([belge(*r[1:5]) for r in parca]).astype(np.float16)
        gecici = dizin / f"p-{no:04d}.yarim.npz"
        np.savez(gecici, vek=vek, id=np.array([r[0] for r in parca], np.int32),
                 yildiz=np.array([r[5] for r in parca], np.int32))  # fmt: skip
        gecici.rename(dizin / f"p-{no:04d}.npz")
        no += 1
        print(
            f"gömme: {b + len(parca)}/{len(satirlar)} · {time.monotonic() - bas:.0f} sn", flush=True
        )
    print(f"{dizin}: {len(var) + len(satirlar)} belge")


if __name__ == "__main__":
    main()
