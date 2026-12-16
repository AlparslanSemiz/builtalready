"""Veri dosyalarının yeri (tek tablo): yeni kök `$XDG_CACHE_HOME`/`~/.cache` altında `kesifci/`.
Lonca döneminin dosyaları (`~/.cache/lonca/katalog`, `~/.cache/lonca/kaynak-dizini`,
`~/.cache/lonca-kesifci`) yeni yerde dosya yokken bulunursa kopyalanmadan, açık yol ayarıyla
(ortam değişkeni) kullanılır; taşımak kullanıcının kararıdır (`kesifci durum` gösterir).
Kullanıcının kendi verdiği değişken her zaman geçerlidir."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Veri:
    """Veri dosyası ya da dizini: ortam değişkeni, yeni ve eski yer (önbellek kökünden göreli)."""

    ad: str
    degisken: str
    yeni: str
    eski: str
    ne: str


VERILER = (
    Veri("katalog", "KESIF_KATALOG", "kesifci/katalog/katalog.db",
         "lonca/katalog/katalog.db", "GitHub depo kataloğu (OSSInsight dökümü, ODC-BY)"),
    Veri("taze", "KESIF_TAZE", "kesifci/katalog/taze.db",
         "lonca/katalog/taze.db", "katalog dışı yeni depolar (ClickHouse açık verisi)"),
    Veri("ihtiyac", "KESIF_IHTIYAC", "kesifci/katalog/ihtiyac.db",
         "lonca/katalog/ihtiyac.db", "ihtiyaç metni (awesome, tldr, Debian tarifleri)"),
    Veri("kaynak-dizini", "KESIF_KAYNAK_DOSYA", "kesifci/kaynak-dizini/dizin.db",
         "lonca/kaynak-dizini/dizin.db", "awesome listeleri ve hub dizini"),
    Veri("gomme", "", "kesifci/katalog/gomme-en", "lonca/katalog/gomme-en",
         "derin kipin gömme dizini (isteğe bağlı; katalogun yanında)"),
    Veri("onbellek", "KESIF_ONBELLEK", "kesifci/onbellek", "lonca-kesifci",
         "GitHub, model, web, Homebrew önbelleği"),
    Veri("sinav", "KESIF_SINAV_GECMIS", "kesifci/sinav/gecmis.jsonl",
         "lonca/sinav/gecmis.jsonl", "sınav geçmişi"),
)  # fmt: skip


def onbellek_koku() -> Path:
    """`$XDG_CACHE_HOME` ya da `~/.cache`."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def coz(v: Veri) -> tuple[str, Path]:
    """(kaynak, yol): `ayar` (kullanıcının değişkeni), `yeni`, `eski` ya da `yok` (yeni yer)."""
    if v.degisken and (deger := os.environ.get(v.degisken)):
        return "ayar", Path(deger)
    kok = onbellek_koku()
    if (kok / v.yeni).exists():
        return "yeni", kok / v.yeni
    if (kok / v.eski).exists():
        return "eski", kok / v.eski
    return "yok", kok / v.yeni


def ayarla() -> None:
    """Yalnız eski yerde bulunan veri için değişkeni o yola kurar (kopya yok); öteki durumda
    modüllerin varsayılanı zaten yeni yerdir. Gömme dizini katalogun yanındadır."""
    for v in VERILER:
        kaynak, yol = coz(v)
        if v.degisken and kaynak == "eski":
            os.environ[v.degisken] = str(yol)
