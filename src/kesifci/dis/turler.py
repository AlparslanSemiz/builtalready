"""Çekirdek türler (alanlar/omurga-mvp.md §4): yalnız veri; G/Ç yok."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Olcut:
    """Kabul ölçütü (müdür yazar, yapılıdır; komut dizgesi yok): `ci` ise test yolları ve isteğe
    bağlı `-k` ifadesi, `canli` ise modelsiz yoklamanın adı; `taban` kirmizi ya da yesil."""

    yeniden: str
    taban: str
    testler: tuple[str, ...] = ()
    k: str | None = None
    yoklama: str | None = None


@dataclass(frozen=True)
class DegisenDosya:
    """Farkın bir dosyası (bağdaştırıcı `git diff --raw --numstat`'tan üretir): durum A, M, D ya da
    R; ikili dosyada satır sayıları None; `kip` git dosya kipi (120000 bağ, 160000 alt modül)."""

    yol: str
    durum: str
    eklenen: int | None
    silinen: int | None
    kip: str = "100644"
    eski_yol: str | None = None


@dataclass(frozen=True)
class KabulTesti:
    """Müdürün ayrı, önceki PR'da yazdığı kabul testi; yolu işçinin izinli yollarında olamaz."""

    yol: str
    pr: int


@dataclass(frozen=True)
class Brif:
    """Brifin makinece okunan kısmı: kart gövdesindeki TOML bloğu (şema `omurga/sema/brif.json`)."""

    izinli_yollar: tuple[str, ...]
    olcutler: tuple[Olcut, ...]
    kabul_testi: KabulTesti
    efor: str
    model_sinifi: str
    okunacak: tuple[str, ...] = ()
    kapsam_disi: tuple[str, ...] = ()
    ebeveyn: int | None = None
    hazir_arac: dict | None = None


@dataclass(frozen=True)
class Kart:
    """İş kartı (GitHub issue): gövdedeki `izinli_yollar` (kök kartta işin kapsamı) ve sahibin
    `onay` yorumları (yazar, zaman); `son_duzenleme` gövdenin son düzenlenme anı."""

    no: int
    baslik: str
    yazar: str
    izinli_yollar: tuple[str, ...] = ()
    onaylar: tuple[tuple[str, datetime], ...] = ()
    son_duzenleme: datetime | None = None


@dataclass(frozen=True)
class KapiSonucu:
    """Modelsiz kapının sonucu: geçti mi, geçmediyse nedenleri; `ek_goz` doluysa kapı geçse de iş
    kendiliğinden birleşmez (insan ya da bağımsız göz ister)."""

    gecti: bool
    nedenler: tuple[str, ...] = ()
    ek_goz: tuple[str, ...] = ()


@dataclass(frozen=True)
class KapiAyari:
    """Ön kapının listeleri: `kilitli` (ayar.toml) ve pytest'in test dosyası desenleri
    (pyproject `python_files`)."""

    kilitli: tuple[str, ...]
    test_desenleri: tuple[str, ...]


@dataclass(frozen=True)
class KotaOkumasi:
    """`rate_limit_event`'ten okunan kullanım yüzdesi; `sifirlanma` (resetsAt) anında geçersiz."""

    yuzde: float
    sifirlanma: datetime


@dataclass(frozen=True)
class KotaAyari:
    """Kota eşiği (yüzde) ve günlük işçi koşusu tavanı (omurga §6)."""

    esik_yuzde: float
    gunluk_tavan: int
