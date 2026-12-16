"""`kesifci` komutu: `kesifci "<ihtiyaç>" [bayraklar]` (hızlı arama; bayraklar `once_var_mi`
ile aynı: `--json`, `--modelsiz`, `--derin`, `--amac` …), `kesifci ara "<ihtiyaç>"` (aynısı;
sorgu bir alt komut adıysa), `kesifci kur`, `kesifci durum`,
`kesifci yenilik` (haftalık yeni araç taraması), `kesifci sinav <dosya>`. İç komutlar
(kurucular ve gömme aramasının ayrı süreci) adıyla çağrılır. Her komuttan önce veri yolları çözülür
(`yollar`)."""

import importlib
import sys

from kesifci import yollar

# ad: (modül, işlev); `ara` ve alt komutsuz çağrı `once_var_mi.main`
KOMUTLAR = {
    "kur": ("kesifci.bakim", "kur"),
    "durum": ("kesifci.bakim", "durum"),
    "yenilik": ("kesifci.yenilik", "main"),
    "katalog-kur": ("kesifci.katalog_kur", "main"),
    "taze-kur": ("kesifci.katalog_kur", "taze"),
    "ihtiyac-kur": ("kesifci.ihtiyac_kur", "main"),
    "kaynak-kur": ("kesifci.kaynak_kur", "main"),
    "gomme-kur": ("kesifci.gomme_kur", "main"),
    "gomme-ara": ("kesifci.gomme_ara", "main"),
}


def yonlendir(arg: list[str]) -> tuple[str, str, list[str]]:
    """(modül, işlev, argümanlar): alt komut, `sinav` (`--sinav` bayrağına çevrilir) ya da arama."""
    bas, kalan = (arg[0], arg[1:]) if arg else ("", [])
    if bas in KOMUTLAR:
        return *KOMUTLAR[bas], kalan
    if bas == "sinav":
        return "kesifci.once_var_mi", "main", ["--sinav", *kalan]
    return "kesifci.once_var_mi", "main", kalan if bas == "ara" else arg


def main(arg: list[str] | None = None) -> None:
    """Komut satırı girişi."""
    modul, islev, kalan = yonlendir(sys.argv[1:] if arg is None else arg)
    if islev != "durum":  # durum çözümü kendisi gösterir (ayar, yeni, eski, yok)
        yollar.ayarla()
    getattr(importlib.import_module(modul), islev)(kalan)


if __name__ == "__main__":
    main()
