"""Keşif hattında sorgu genişletme ve sıralama (saf): terimler, GitHub arama varyantları, ilgi
(sorgu terimi ya da eş anlamlısı adayın adında, açıklamasında, konularında geçiyor mu) ve puan.
Puan yalnız yıldız değildir: ilgi, kaynakların kendi sıralaması (RRF), kaç kaynakta göründüğü,
kullanım (indirme, bağımlı, awesome), bakım tazeliği, lisans ve arşiv. Ağırlıklar ve seçenekler
altın sette (çekirdek, doğal) ve 15.12 haftalık setinde ölçülerek seçildi: ikisi de artık ayarlı
(görülmüş) settir, ezber dışı isabeti yalnız görülmemiş yeni haftalık sorular ölçer. 4. turun
kullanım ağırlığı ve havuza göre ilgi `omurga/kesif/gelistirme.toml`'a (ayarlı) bakılarak
seçildi. Aşırı uydurmamak için ağırlıklar az ve yuvarlak tutuldu."""

import itertools
import math
import re
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

from omurga.kesif.kurallar.temel import Aday, doldur, gecen, kucuk

Sozluk = dict[str, Any]  # `omurga/kesif/sozluk.toml` (şemalı): dolgu, diller, es_anlam, ...


def terimler(sorgu: str, sozluk: Sozluk) -> tuple[list[str], str | None]:
    """Aramaya girecek sözcükler ve dil süzgeci: dolgu ve -ly zarfı düşer, dil adı süzgece döner."""
    sozler, dil, dolgu = [], None, set(sozluk["dolgu"])
    for s in re.findall(r"[\w-]+", kucuk(sorgu)):
        if s in sozluk["diller"] and dil is None:
            dil = sozluk["diller"][s]
        elif {s, tekil(s)} & dolgu or (s.endswith("ly") and len(s) > 4) or s in sozler:
            continue
        else:
            sozler.append(s)
    return sozler, dil


README = " in:name,description,readme"  # bu varyantın bulduğu adayın README girişi okunur
UZUN = 4  # daha çok terimde bütün terimler birlikte (VE) hemen hiç eşleşmez: yalnız ikililer


def tekil(soz: str) -> str:
    """Kaba tekil (GitHub araması çoğulu tekile eşlemiyor: sessions ≠ session): ies → y; ches, shes,
    xes, sses → es düşer; yoksa s düşer."""
    if len(soz) <= 4 or soz.endswith(("ss", "us", "is")):
        return soz
    if soz.endswith("ies"):
        return soz[:-3] + "y"
    return soz[:-2] if soz.endswith(("ches", "shes", "xes", "sses")) else soz.removesuffix("s")


def varyantlar(
    sorgu: str, sozluk: Sozluk, azami: int = 8, guclu: Sequence[tuple[str, str]] = ()
) -> list[tuple[str, str | None]]:
    """GitHub repo araması için en çok `azami` (sorgu, sıralama) varyantı, öncelik sırasıyla: tam
    terimler, eş anlamlısı (eşi olmayan terim tekil), README'de de geçenler (yıldıza
    göre: açıklaması terimi taşımayan yerleşik araç), iki-üç terimde birleşik konu
    (`topic:a-b-c`), bütün ikililer (cümlede komşu olanlar önce; özgün biçimden sonra tekili),
    iki terimde tekli konular. `UZUN`'dan çok terimde tam terim ve README varyantları düşer
    (VE eşleşmesi boş döner; sınır ikililere kalır). Konu ve
    ikililer yıldıza göre sıralanır (ikili çok genel eşleşir: yerleşik araç öne gelsin). Uzun
    cümlede `guclu` çiftler (katalogda birlikte geçme gücüyle sıralı) komşulardan önce gelir. Her
    varyanta dil süzgeci; tekrarlar düşer."""
    sozler, dil = terimler(sorgu, sozluk)
    if not sozler:
        return []
    tek = [tekil(s) for s in sozler]
    es = [sozluk["es_anlam"].get(s, [t])[0] for s, t in zip(sozler, tek, strict=True)]
    sira = sorted(itertools.combinations(range(len(tek)), 2), key=lambda c: c[1] - c[0])
    # komşu önce: ad öbeği (container image); özgün biçim önce (kubernetes, postgres addır), tekili
    # sonra (GitHub çoğulu tekile eşlemez: sessions ≠ session). Kısa sorguda her ikilinin iki
    # biçimi yan yana; uzun cümlede önce bütün komşu ikililerin özgünü (sınır kapsamaya kalsın).
    ozgun, tekli = [(sozler[i], sozler[j]) for i, j in sira], [(tek[i], tek[j]) for i, j in sira]
    ikili = (
        [*guclu[: azami // 2], *ozgun, *tekli]  # uzun cümlede önce katalogda güçlü çiftler
        if len(sozler) > UZUN
        else [b for c in zip(ozgun, tekli, strict=True) for b in c]
    )
    aday = []
    if len(sozler) <= UZUN:
        aday += [
            (" ".join(sozler), None),
            (" ".join(es), None),
            (" ".join(sozler) + README, "stars"),
        ]
    if len(sozler) in (2, 3):
        aday += [(f"topic:{'-'.join(sozler)}", "stars")]
    aday += [(" ".join(i), "stars") for i in ikili]
    if len(sozler) == 2:
        aday += [(f"topic:{s}", "stars") for s in sozler]
    ek = f" language:{dil}" if dil else ""
    return list(dict.fromkeys((q + ek, sira) for q, sira in aday))[:azami]


def sigdir(sozler: Sequence[str], azami: int) -> str:
    """Sözcükleri sırayla, boşlukla birleşik metin `azami` karakteri aşmayacak kadar alır."""
    metin = ""
    for s in sozler:
        if len(f"{metin} {s}".strip()) > azami:
            break
        metin = f"{metin} {s}".strip()
    return metin or sozler[0][:azami]


def kumeler(sorgu: str, sozluk: Sozluk) -> list[set[str]]:
    """Her arama terimi için {terim, eş anlamlıları} kümesi (ilgi ölçüsü)."""
    sozler, _ = terimler(sorgu, sozluk)
    return [{s, *sozluk["es_anlam"].get(s, [])} for s in sozler]


def ilgi(aday: Aday, terim_kumeleri: Sequence[set[str]]) -> float:
    """Terim kümelerinden kaçının adayın metninde (ad, açıklama, konu, README girişi) geçtiği."""
    if not terim_kumeleri:
        return 0.0
    metin = f"{aday.get('metin') or aday['ad']} {aday.get('readme_giris', '')}"
    metin = re.sub(r"[-_/]", " ", metin)
    return sum(any(gecen([t], metin) for t in k) for k in terim_kumeleri) / len(terim_kumeleri)


def rrf(sira: int, k: int = 10) -> float:
    """Karşılıklı sıra kaynaşması (reciprocal rank fusion) katkısı: kaynağın kendi sıralaması
    (GitHub en iyi eşleşme, npm/crates arama puanı) birden çok varyantta toplanır."""
    return 1 / (k + sira)


def rrf_sirasi(listeler: Iterable[Sequence[str]], agirliklar: Sequence[float] = ()) -> list[str]:
    """Sıralı ad listelerinin RRF (`rrf`, k = 10) kaynaşması: ad başına sıra katkıları (liste
    ağırlığıyla; verilmeyen 1) toplanır; eşitlikte ilk görünen önce. Model yolu (`kaynastir`) ve
    ihtiyaç metni (`ihtiyac`)."""
    puan: dict[str, float] = {}
    for i, liste in enumerate(listeler):
        agirlik = agirliklar[i] if i < len(agirliklar) else 1.0
        for sira, ad in enumerate(liste, 1):
            puan[ad] = puan.get(ad, 0.0) + agirlik * rrf(sira)
    return sorted(puan, key=lambda ad: -puan[ad])


# Uzun cümlenin kendi listesi kaynaşmada yarım oy (8. tur): modelsiz cümle listesi ölçülen en zayıf
# listedir (geliştirme setinde modelsiz cümle ilk 10: 16/20, kısa 18/20; Türkçe cümlede ilk 5'i
# alakasız, kullanım sınaması 15.12), eşit oyla kısa sorgunun tek listede bulduğunu bastırır.
OZGUN_AGIRLIGI = 0.5


def kaynastir(ozgun: list[Aday], ekler: list[list[Aday]], adlar: list[Aday]) -> list[Aday]:
    """Model yolu (plan 2.6): özgün liste, her yeniden yazılmış sorgunun listesi ve katalogda
    çözülen ad tahminleri RRF (`rrf_sirasi`) ile tek sıraya kaynaşır; aday satırı ilk göründüğü
    listeden gelir, modelin katkısı `kaynak`ta görünür ("model-sorgu", "model-ad"); sonraki
    listedeki tarif kaynakları (`tarif`, atıf) ve bilinen ölçüler ("?" ya da None hücrelere,
    `temel.doldur`) satıra eklenir, sırayı değiştirmez. Özgün cümle
    listesi yarım oy (`OZGUN_AGIRLIGI`). Eşitlikte özgün sıra."""
    satir: dict[str, Aday] = {}
    etiketli = [("", ozgun), *(("model-sorgu", e) for e in ekler), ("model-ad", adlar)]
    for etiket, liste in etiketli:
        for a in liste:
            var = satir.setdefault(a["ad"].lower(), a)
            if etiket and etiket not in var["kaynak"]:
                var["kaynak"].append(etiket)
            if var is not a:
                doldur(var, a)  # "?" hücre sonraki listenin bilinen değeriyle dolar
            if var is not a and a.get("tarif"):
                var["tarif"] = list(dict.fromkeys([*var.get("tarif", []), *a["tarif"]]))
    sira = rrf_sirasi([[a["ad"].lower() for a in liste] for _, liste in etiketli], [OZGUN_AGIRLIGI])
    return [satir[k] for k in sira]


def _log(deger: object) -> float:
    return math.log10(1 + deger) if isinstance(deger, int) and deger > 0 else 0.0


# Kullanım kanıtının ekosistem içi log ölçeği: log10(değer) / log10(o ekosistemin tavanı), en çok
# 1. Tavanlar her kaynağın en çok kullanılanlarının düzeyidir (aylık indirme: npm ≈ 3·10⁹, PyPI ≈
# 10⁹, crates ≈ 3·10⁷; yıldız ≈ 3·10⁵; Homebrew 30 günlük kurulum ≈ 5·10⁵; bağımlı depo ≈ 10⁵).
# Bilinmeyen kanıt cezalandırmaz: adayın en güçlü kanıtı sayılır (npm indirmesi şişkin diye Go
# aracı geride kalmaz).
KULLANIM = 8  # kanıt ağırlığı (4. tur: 4 → 8; 10k ile 100k yıldız arası 0,73 ↔ 0,91 log farkı
# 4'le 0,7 puandan azdı, kaynak sayısı ve RRF'nin gürültüsü altında kalıyordu)
TAVAN = {"npm": 9.5, "pypi": 9.0, "cargo": 7.5, "yildiz": 5.5, "brew": 5.7, "bagimli": 5.0}


def kullanim(aday: Aday) -> float:
    """En güçlü kullanım kanıtı, 0-1 (yıldız, ekosisteminde indirme, bağımlı, Homebrew kurulumu)."""
    kanit = [
        ("yildiz", aday["yildiz"]),
        (aday.get("eko") or "npm", aday.get("indirme_ay")),
        ("bagimli", aday.get("bagimli")),
        ("brew", aday.get("brew_kurulum")),
    ]
    return min(1.0, max(_log(d) / TAVAN.get(e, TAVAN["npm"]) for e, d in kanit))


def _son_tarih(aday: Aday) -> date | None:
    tarihler = [aday.get(k) for k in ("son_surum", "son_itme")]
    gecerli = [t for t in tarihler if isinstance(t, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", t)]
    return date.fromisoformat(max(gecerli)) if gecerli else None


def kalite_notlari(aday: Aday, bugun: date) -> list[str]:
    """Adayı geride bırakan kısa notlar (eleme değil): arşivli, 2 yıldır güncelleme yok, lisans
    algılanmadı ya da belirsiz, kullanım izi yok (20 yıldızdan az; indirme, bağımlı, awesome
    yok)."""
    son = _son_tarih(aday)
    yildiz = aday["yildiz"] if isinstance(aday["yildiz"], int) else 0
    izi = any(
        isinstance(aday.get(k), int) and aday[k] > 0
        for k in ("indirme_ay", "bagimli", "awesome", "brew_kurulum")
    )
    notlar = [
        ("arşivli", bool(aday.get("arsiv"))),
        ("2 yıldır güncelleme yok", son is not None and (bugun - son).days > 2 * 365),
        ("lisans algılanmadı", aday["lisans"] == "yok"),  # GitHub algılamadı; yok demek değil
        ("lisans belirsiz", aday["lisans"] == "NOASSERTION"),
        ("kullanım izi yok", isinstance(aday["yildiz"], int) and yildiz < 20 and not izi),
    ]
    return [n for n, var in notlar if var]


def puan(aday: Aday, terim_kumeleri: Sequence[set[str]], bugun: date, enust: float = 1.0) -> float:
    """Sıralama puanı: ilgi ağır basar; kullanım (yıldız, indirme, bağımlı, awesome bölümü) ilgiyle
    ölçeklenir (ünlü ama ilgisiz aday öne geçmesin); kaynak sırası (RRF), kaynak çokluğu ve son
    bir yılda bakım ekler; her kalite notu belirgin düşürür (arşiv iki kat). İlgi havuzun en
    iyisine (`enust`) göredir: uzun cümlede hiçbir aday bütün terimleri taşımaz, en ilgililer
    arasında kullanım yine tam ağırlıkla ayırsın."""
    kaynak = {e.split(" (")[0] for e in aday["kaynak"]} - {"komşu"}
    uyum = ilgi(aday, terim_kumeleri) / enust if enust > 0 else 0.0
    son = _son_tarih(aday)
    return (
        4 * uyum
        + uyum * (KULLANIM * kullanim(aday) + _log(aday.get("awesome")))
        + 1.5 * (len(kaynak) - 1)
        + 8 * aday.get("rrf", 0.0)
        + (son is not None and (bugun - son).days <= 365)
        - 1.5 * (len(kalite_notlari(aday, bugun)) + bool(aday.get("arsiv")))
    )


def komsu_konular(
    adaylar: Iterable[Aday], terim_kumeleri: Sequence[set[str]], genel: set[str], azami: int = 3
) -> list[str]:
    """Sözde ilgi geri beslemesi: ilgili ilk adayların (ilgi ≥ 0,5) GitHub konularından sorguda
    olmayan, genel olmayan ve en az iki adayda geçen en sık `azami` konu."""
    sorgu = {t for k in terim_kumeleri for t in k}
    sayac = {}
    for a in adaylar:
        if ilgi(a, terim_kumeleri) < 0.5:
            continue
        for konu in a.get("konular") or []:
            if konu not in genel and not set(konu.split("-")) <= sorgu:
                sayac[konu] = sayac.get(konu, 0) + 1
    sik = sorted((k for k, n in sayac.items() if n >= 2), key=lambda k: (-sayac[k], k))
    return sik[:azami]


def sirala(adaylar: Iterable[Aday], terim_kumeleri: Sequence[set[str]], bugun: date) -> list[Aday]:
    """Puana göre azalan (ilgi havuzun en ilgili adayına göre); eşitlikte yıldız."""
    adaylar = list(adaylar)
    enust = max((ilgi(a, terim_kumeleri) for a in adaylar), default=1.0)

    def anahtar(a: Aday) -> tuple[float, int]:
        yildiz = a["yildiz"] if isinstance(a["yildiz"], int) else -1
        return (-puan(a, terim_kumeleri, bugun, enust), -yildiz)

    return sorted(adaylar, key=anahtar)


OLU_YAS, OLU_KULLANIM, OLU_GERI = 2 * 365, 0.4, 10  # gün; kullanım (0-1); kaç canlı adayın ardına


def olu(aday: Aday, bugun: date) -> bool:
    """Ölü aday: arşivli ya da `OLU_YAS`'tan uzun süredir ne itme ne sürüm, üstelik kullanım izi
    zayıf (`kullanim` < `OLU_KULLANIM`: ≈ 150 yıldız ya da ayda birkaç bin indirmenin altı).
    Bitmiş ama çok kullanılan araç ölü sayılmaz; tarihi bilinmeyen aday da."""
    son = _son_tarih(aday)
    eski = son is not None and (bugun - son).days > OLU_YAS
    return bool(aday.get("arsiv")) or (eski and kullanim(aday) < OLU_KULLANIM)


def olu_geriye(adaylar: Sequence[Aday], bugun: date) -> list[Aday]:
    """Son tablo sırası: her ölü aday (`olu`) kendisinden sonraki ilk `OLU_GERI` canlı adayın
    ardına geçer (eleme değil; ölüler kendi aralarında sırasını korur). Puan ilgi ve kaynak sırası
    yüzünden bakımsız küçük depoyu bakımlı kütüphanenin önüne koyabiliyor."""
    canli, sira, bekleyen = 0, [], []  # bekleyen: (kaç canlıdan sonra çıkacağı, aday)
    for a in adaylar:
        if olu(a, bugun):
            bekleyen.append((canli + OLU_GERI, a))
            continue
        sira.append(a)
        canli += 1
        while bekleyen and bekleyen[0][0] <= canli:
            sira.append(bekleyen.pop(0)[1])
    return sira + [a for _, a in bekleyen]


def hn_uygun(baslik: str, link: str | None, terim_kumeleri: Sequence[set[str]]) -> bool:
    """HN sonucu aday olur yalnız bağlantı GitHub deposuysa ve başlıkta bir sorgu terimi geçerse."""
    depo = re.fullmatch(r"https?://github\.com/[\w.-]+/[\w.-]+/?", link or "")
    return bool(depo) and any(gecen([t], baslik) for k in terim_kumeleri for t in k)
