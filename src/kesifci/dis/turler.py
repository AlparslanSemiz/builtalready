"""Çekirdek türler (alanlar/omurga-mvp.md §4): yalnız veri; G/Ç yok."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

HukumSonucu = Literal["gecti", "ret", "hukum_yok"]
HUKUM_SONUCLARI: tuple[HukumSonucu, ...] = ("gecti", "ret", "hukum_yok")  # sema/hukum.json ile aynı


@dataclass(frozen=True)
class Olcut:
    """Kabul ölçütü (müdür yazar, yapılıdır; komut dizgesi yok): `ci` ise test yolları ve isteğe
    bağlı `-k` ifadesi; `taban` kirmizi ya da yesil. `canli` ölçütün yoklama adını şema doğrular;
    alan, yoklamayı koşan bağdaştırıcıyla (sprint 4) gelir: okuyanı olmayan alan tutulmaz."""

    yeniden: str
    taban: str
    testler: tuple[str, ...] = ()
    k: str | None = None


@dataclass(frozen=True)
class DegisenDosya:
    """Farkın bir dosyası (bağdaştırıcı `git diff --raw -M`'den üretir): git durum kodu (A, M, D,
    R100…); `kip` git dosya kipi (120000 sembolik bağ, 160000 alt modül)."""

    yol: str
    durum: str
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
class Onay:
    """Karttaki `onay` yorumu (bağdaştırıcı ayıklar): yazar (silinmiş kullanıcıda boş), yazılma anı
    ve sonradan düzenlenip düzenlenmediği; sayılıp sayılmadığına `guven.alp_onayli` karar verir."""

    yazar: str
    zaman: datetime
    duzenlendi: bool = False


@dataclass(frozen=True)
class Kart:
    """İş kartı (GitHub issue): gövdedeki `izinli_yollar` (kök kartta işin kapsamı), `onay`
    yorumları (yazar, zaman), gövdenin son düzenlenme anı, gövde (brif), etiketler; alt kartta
    GitHub'ın alt kart bağıyla `ebeveyn`. Müdürün doğruladığı brif özeti kartta değil, müdürün
    koşu kaydındadır (`KayitDeposu.brif_ozeti`; yazma izni olan kimlik kartı düzenleyebilir)."""

    no: int
    baslik: str
    yazar: str
    izinli_yollar: tuple[str, ...] = ()
    onaylar: tuple[Onay, ...] = ()
    son_duzenleme: datetime | None = None
    govde: str = ""
    etiketler: tuple[str, ...] = ()
    ebeveyn: int | None = None
    durum_zamani: datetime | None = None  # son durum etiketinin konduğu an (timeline API)
    yukseltme_zamani: datetime | None = None  # son `yukseltme:` etiketinin (sevkin) konduğu an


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


@dataclass(frozen=True)
class Soru:
    """Yapılı soru (kural 7): soru, önerilen cevap ve neden sorulduğu."""

    soru: str
    oneri: str
    neden: str


@dataclass(frozen=True)
class Teslim:
    """İşçinin teslimi (şema `omurga/sema/teslim.json`): akışın okuduğu devir özeti ve yapılı
    soru; `ham` şemalı teslimin tamamıdır (iddialar, kanıtlar, varsayımlar) ve göze aynen gider."""

    ozet: str
    soru: Soru | None = None
    ham: dict = field(default_factory=dict)


@dataclass(frozen=True)
class KanitPaketi:
    """Göze kesilmeden giden kanıt (S1): kartın gövdesi (brif), fark, kapı çıktısı ve işçinin
    şemalı teslimi."""

    govde: str
    fark: str
    kapi_ciktisi: str
    teslim: dict


@dataclass(frozen=True)
class Hukum:
    """Bir gözün ya da gözlerin birleşik kararı: gecti, ret ya da hukum_yok (kanıt eksik); `aile`
    hükmü veren gözün yapılandırmadaki ailesi (akış yazar; modelin beyanı yok sayılır)."""

    sonuc: HukumSonucu
    neden: str
    aile: str
    bulgular: tuple[str, ...] = ()


@dataclass
class KosuKaydi:
    """Bir akış koşusunun kaydı: her model çağrısı (hata olsa da) bir adım; sonuç sınıfı; müdürün
    açtığı alt kartların doğrulanmış gövde özetleri (alt kart no → sha256)."""

    kart: int
    adimlar: list[dict] = field(default_factory=list)
    sonuc: str = "basladi"
    brif_ozetleri: dict[int, str] = field(default_factory=dict)
    run_id: str = ""  # kayıt deposu ilk yazımda verir (zaman önekli)
