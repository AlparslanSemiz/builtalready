"""Çekirdek türler (alanlar/omurga-mvp.md §4): yalnız veri; G/Ç yok."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Olcut:
    """Kabul ölçütü: komutu müdür yazar; `yeniden` ci ya da canli, `taban` kirmizi ya da yesil."""

    komut: str
    yeniden: str
    taban: str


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
    """Modelsiz kapının sonucu: geçti mi, geçmediyse nedenleri."""

    gecti: bool
    nedenler: tuple[str, ...] = ()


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
