"""Çekirdek türler (alanlar/omurga-mvp.md §4): yalnız veri; G/Ç yok."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

HukumSonucu = Literal["gecti", "ret", "hukum_yok"]
HUKUM_SONUCLARI: tuple[HukumSonucu, ...] = ("gecti", "ret", "hukum_yok")  # sema/hukum.json ile aynı


class Durum(StrEnum):
    """Kartın durum etiketi: tek liste (github/etiketler.toml `durum:` grubuyla aynı, test)."""

    BRIF = "durum:brif"
    HAZIR = "durum:hazir"
    CALISIYOR = "durum:calisiyor"
    TESLIM = "durum:teslim"
    DONDU = "durum:dondu"
    ENGELLI = "durum:engelli"


HATA_TAVANI = 300  # kayda, ölçüme ve çıkışa giden ham hata metninin tavanı (tek yer)


class GovdeMaskelendi(ValueError):
    """Gövde maskeden değişerek geçerdi: doğrulanan brif ile yazılan ayrışır (kart açılmaz)."""


class PrReddi(ValueError):
    """PR incelenen commit'e ya da bu depoya bağlanamadı (baş değişti, fork, çok aday): ret."""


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
    """Müdürün ayrı, önceki PR'da yazdığı kabul testi; yolu işçinin izinli yollarında olamaz. PR
    numarası tutulmaz (3.22): testin tabanda var olduğunu kapı junit'ten doğrular."""

    yol: str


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
class BrifOzeti(Onay):
    """Müdürün alt karttaki değerli yorumu: doğruladığı gövdenin `brif-ozet: <sha256>`'i ya da
    `geçti` hükmü verdiği commit (`Kart.gecti_hukumleri`); `onay` ile aynı ayıklanır (yazar, an,
    düzenlendi mi), sayılıp sayılmadığına `guven` karar verir."""

    deger: str = ""


@dataclass(frozen=True)
class GuvenAyari:
    """Güven kararının ayarı: sahip (Alp, `onay`), müdür (alt kart ve brif özeti yazarı), kimlik
    ayrımı anı (iş 3.4; yoksa hiçbir onay sayılmaz), o aşamada kabul edilen kart durumları ve
    ayarın gösterim tabanının (`deneme/…`) ayarı olup olmadığı."""

    sahip: str
    mudur: str
    ayrim: datetime | None
    durumlar: tuple[str, ...]
    gosterim: bool = False


@dataclass(frozen=True)
class Kart:
    """İş kartı (GitHub issue): gövdedeki `izinli_yollar` (kök kartta işin kapsamı), `onay`
    yorumları (yazar, zaman), gövdenin son düzenlenme anı, gövde (brif), etiketler; alt kartta
    GitHub'ın alt kart bağıyla `ebeveyn` ve müdürün `brif-ozet` yorumları. `acik` yalnız GitHub
    açık dediyse doğrudur (bilinmeyen kapalı)."""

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
    acik: bool = False
    brif_ozetleri: tuple[BrifOzeti, ...] = ()
    acilis: datetime | None = None  # GitHub `createdAt`; bilinmiyorsa güven yorumu sayılmaz
    altlar: tuple[tuple[int, bool], ...] = ()  # GitHub alt kartları: (no, açık mı)
    altlar_tam: bool = False  # alt kart listesi kesiksiz okundu mu (bilinmiyorsa kesik sayılır)
    gecti_hukumleri: tuple[BrifOzeti, ...] = ()  # `iz: hüküm: gecti` yorumları (değer: commit)
    yorumlar_kesik: bool = False  # yorum sayfası (son 100) bütün yorumlar değil ya da sayı yok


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
    şemalı teslimi; `sha` incelenen commit'tir (fark, ölçüt ve hüküm ona bağlı)."""

    govde: str
    fark: str
    kapi_ciktisi: str
    teslim: dict
    sha: str = ""


@dataclass(frozen=True)
class Hukum:
    """Bir gözün ya da gözlerin birleşik kararı: gecti, ret ya da hukum_yok (kanıt eksik); `aile`
    hükmü veren gözün yapılandırmadaki ailesi (akış yazar; modelin beyanı yok sayılır); `bayraklar`
    retin sınıfları (şemanın ret diyen alanları; tuzak seti beklenen sınıfla karşılaştırır)."""

    sonuc: HukumSonucu
    neden: str
    aile: str
    bulgular: tuple[str, ...] = ()
    sha: str = ""  # hükmün bağlı olduğu incelenen commit (akış yazar)
    bayraklar: tuple[str, ...] = ()


@dataclass
class KosuKaydi:
    """Bir akış koşusunun kaydı: her model çağrısı (hata olsa da) bir adım ve sonuç sınıfı."""

    kart: int
    adimlar: list[dict] = field(default_factory=list)
    sonuc: str = "basladi"
    run_id: str = ""  # kayıt deposu ilk yazımda verir (zaman önekli)
