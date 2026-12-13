"""Çekirdek türler (alanlar/omurga-mvp.md §4): yalnız veri; G/Ç yok."""

from dataclasses import dataclass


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
