"""`kesifci kur` (bütün veri dosyalarını sırayla kurar ya da günceller) ve `kesifci durum` (hangi
veri var, nerede, yaşı, boyutu; model ve GitHub CLI erişimi). Kurulumun kendisi kurucu modüllerdedir
(`katalog_kur`, `kaynak_kur`, `ihtiyac_kur`, `gomme_kur`); burada yalnız sıra ve özet."""

import argparse
import importlib
import importlib.util
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from kesifci import yollar

# (ad, modül, işlev, gerekli paket, her koşuda mı); ihtiyaç metni katalog ve dizin ister
ADIMLAR = (
    ("katalog", "kesifci.katalog_kur", "main", "duckdb", False),
    ("taze", "kesifci.katalog_kur", "taze", "", True),
    ("kaynak-dizini", "kesifci.kaynak_kur", "main", "", True),
    ("ihtiyac", "kesifci.ihtiyac_kur", "main", "", False),
    ("gomme", "kesifci.gomme_kur", "main", "fastembed", False),
)


def plan(yenile: bool, gomme: bool, var: Callable[[str], bool]) -> list[str]:
    """Koşulacak adımlar: her koşuda olanlar, yoksa ya da `--yenile` ise ötekiler; gömme
    istenirse."""
    return [
        ad for ad, _, _, _, her in ADIMLAR
        if (ad != "gomme" or gomme) and (her or yenile or not var(ad))
    ]  # fmt: skip


def _var(ad: str) -> bool:
    veri = next(v for v in yollar.VERILER if v.ad == ad)
    return yollar.coz(veri)[0] != "yok"


def kur(argv: list[str]) -> None:
    """Veri dosyalarını sırayla kurar; ilk düşen adımda durur (sonrakiler ona bağlı)."""
    ayr = argparse.ArgumentParser(prog="kesifci kur", description="Veri dosyalarını kurar.")
    ayr.add_argument("--yenile", action="store_true", help="var olanları da baştan kur")
    ayr.add_argument("--gomme", action="store_true", help="derin kipin gömme dizini (fastembed)")
    ayr.add_argument("--kuru", action="store_true", help="yalnız planı yaz")
    arg = ayr.parse_args(argv)
    adimlar = plan(arg.yenile, arg.gomme, _var)
    print("kesifci kur: " + (" → ".join(adimlar) or "yapılacak adım yok"))
    if arg.kuru:
        return
    for ad, modul, islev, paket, _ in ADIMLAR:
        if ad not in adimlar:
            continue
        if paket and importlib.util.find_spec(paket) is None:
            ek = "kur" if ad == "katalog" else "gomme"
            raise SystemExit(f"kesifci kur: {ad} için {paket} gerekli: kesifci[{ek}] ile kurun")
        print(f"kesifci kur: {ad} …", flush=True)
        bas = time.monotonic()
        getattr(importlib.import_module(modul), islev)([])
        print(f"kesifci kur: {ad} bitti ({time.monotonic() - bas:.0f} sn)")


def _boyut(yol: Path) -> int:
    if yol.is_file():
        return yol.stat().st_size
    return sum(p.stat().st_size for p in yol.rglob("*") if p.is_file()) if yol.is_dir() else 0


def _erisim() -> dict[str, str]:
    """Model CLI'ları ve gh: kurulu mu; gh için giriş var mı (çıktı okunmaz, yalnız çıkış kodu)."""
    sonuc = {ad: "var" if shutil.which(ad) else "yok" for ad in ("codex", "claude", "gh")}
    if sonuc["gh"] == "var":
        gh = subprocess.run(["gh", "auth", "status"], capture_output=True, timeout=20, check=False)
        kod = gh.returncode
        sonuc["gh"] = "giriş var" if kod == 0 else "giriş yok (anonim, saatte 60 istek)"
    return sonuc


def durum(argv: list[str]) -> None:
    """Veri dosyalarının durumu ve CLI erişimi (tablo ya da `--json`)."""
    ayr = argparse.ArgumentParser(prog="kesifci durum", description="Veri ve erişim durumu.")
    ayr.add_argument("--json", action="store_true")
    arg = ayr.parse_args(argv)
    satirlar = []
    for v in yollar.VERILER:
        kaynak, yol = yollar.coz(v)
        var = yol.exists()
        yas = round((time.time() - yol.stat().st_mtime) / 86400, 1) if var else None
        mb = round(_boyut(yol) / 2**20, 1) if var else None
        satirlar.append(
            {"ad": v.ad, "kaynak": kaynak, "yol": str(yol), "ne": v.ne, "mb": mb, "yas_gun": yas}
        )
    erisim = _erisim()
    if arg.json:
        print(json.dumps({"veri": satirlar, "erisim": erisim}, ensure_ascii=False, indent=2))
        return
    for s in satirlar:
        ek = f"{s['mb']} MB, {s['yas_gun']} gün" if s["mb"] is not None else "yok: kesifci kur"
        print(f"{s['ad']:<14} {s['kaynak']:<5} {ek:<24} {s['yol']}")
    if any(s["kaynak"] == "eski" for s in satirlar):
        print("eski yerdeki dosyalar kopyalanmadan kullanılıyor; taşımak isterseniz "
              f"{yollar.onbellek_koku() / 'kesifci'} altına taşıyın.")  # fmt: skip
    print("erişim: " + ", ".join(f"{a} {d}" for a, d in erisim.items()))
