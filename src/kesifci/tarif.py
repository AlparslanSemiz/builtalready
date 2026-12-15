"""İhtiyaç metni (başka ellerin yazdığı tarifler: awesome madde ve kategorisi, tldr tanım ve örnek
cümleleri, Debian uzun paket açıklaması) için saf ayrıştırma ve kaynaştırma. Girdi indirilmiş,
güvenilmeyen veridir: yalnız metin olarak ayrıştırılır, depo adı `REPO_ADI` ile doğrulanır.
Eşleme ada göre değil, bağlantıdaki `github.com/sahip/ad` iledir; tldr'de bağlantı yoksa yalnız
tek anlamlı Debian ikilisi ya da Homebrew formül adı. Kaynaştırma kaynak başına ayrı listelerin
RRF'sidir (tek listede birleştirmek uzun belgeye yaslanır: deney 15.12, `kayit/` "6. tur")."""

import re
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from omurga.kurallar.kesif import REPO_ADI
from omurga.kurallar.kesif_sira import rrf

GITHUB = re.compile(r"github\.com[/:]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.IGNORECASE)
SAHTE = frozenset({"sponsors", "orgs", "topics", "features", "marketplace", "apps", "about"})
TLDR_YOLU = re.compile(r"pages\.en/[a-z0-9_-]+/([A-Za-z0-9_+.-]+)\.md")
PARCA_AZAMI = 2000  # tek tarif parçası (karakter); depo × kaynak toplamı kurucuda sınırlı


def github_adi(url: object) -> str | None:
    """Metindeki ilk `github.com/sahip/ad` → küçük harfli "sahip/ad"; yoksa/geçersizse None."""
    m = GITHUB.search(url) if isinstance(url, str) else None
    if not m or m.group(1).lower() in SAHTE:
        return None
    ad = f"{m.group(1)}/{m.group(2).removesuffix('.git')}".lower()
    return ad if REPO_ADI.fullmatch(ad) else None


def paragraflar(metin: str) -> Iterator[dict[str, str]]:
    """Debian denetim dosyası paragrafları: {alan: değer}; devam satırları alt satırla birleşir."""
    for blok in metin.split("\n\n"):
        alan, paragraf = "", {}
        for satir in blok.splitlines():
            if satir[:1] in {" ", "\t"} and alan:
                paragraf[alan] += "\n" + satir[1:]
            elif ":" in satir:
                alan, _, deger = satir.partition(":")
                paragraf[alan] = deger.strip()
        if paragraf:
            yield paragraf


def ikili_depolari(sources: str) -> dict[str, str]:
    """Debian `Sources`: ikili paket adı → GitHub deposu (yalnız Homepage ya da Vcs alanından).
    Birden çok depoya düşen ikili anlamsız sayılır ve düşer."""
    harita: dict[str, str | None] = {}
    for p in paragraflar(sources):
        adresler = (p.get("Homepage"), p.get("Vcs-Git"), p.get("Vcs-Browser"))
        depo = next((d for d in map(github_adi, adresler) if d), None)
        for ikili in filter(None, (i.strip() for i in p.get("Binary", "").split(","))):
            harita[ikili] = depo if harita.get(ikili, depo) == depo else None
    return {i: d for i, d in harita.items() if d}


def debian_tarifleri(ceviri: str, ikili: dict[str, str]) -> Iterator[tuple[str, str]]:
    """Debian `Translation-en`: (depo, uzun açıklama); yalnız depoya eşlenen ikililer."""
    for p in paragraflar(ceviri):
        depo, aciklama = ikili.get(p.get("Package", "")), p.get("Description-en", "")
        if depo and aciklama:
            yield depo, aciklama.replace("\n.", "")[:PARCA_AZAMI]


def tldr_sayfasi(metin: str) -> tuple[str | None, str]:
    """tldr sayfası: ("More information" bağlantısındaki depo, tanım + örnek açıklamaları)."""
    depo, parca = None, []
    for satir in metin.splitlines():
        s = satir.strip()
        if s.startswith("> More information:"):
            depo = github_adi(s)
        elif s.startswith(("> ", "- ")):
            parca.append(s[2:].rstrip(":"))
    return depo, "\n".join(parca)[:PARCA_AZAMI]


def tldr_deposu(komut: str, bag: str | None, adlar: Sequence[dict[str, str]]) -> str | None:
    """Sayfanın deposu: bağlantı GitHub'sa o; değilse komut adı sözlüklerde (Debian ikilisi,
    Homebrew formülü) tek bir depoya düşüyorsa o; yoksa None (ada göre tahmin yok)."""
    if bag:
        return bag
    adaylar = {d for harita in adlar if (d := harita.get(komut))}
    return adaylar.pop() if len(adaylar) == 1 else None


def awesome_parcalari(madde: Any) -> tuple[str | None, list[str]]:  # güvenilmeyen JSON nesnesi
    """awesome.ecosyste.ms liste maddesi: (depo, [madde adı, açıklama, kategori, alt kategori,
    projenin bütün listelerdeki kategorileri]). Depo yoksa ya da biçim bozuksa (None, [])."""
    proje = madde.get("project") if isinstance(madde, dict) else None
    if not isinstance(proje, dict):
        return None, []
    depo_bilgisi = proje.get("repository")
    html = depo_bilgisi.get("html_url") if isinstance(depo_bilgisi, dict) else None
    depo = github_adi(proje.get("url")) or github_adi(html)
    alanlar = [madde.get(a) for a in ("name", "description", "category", "sub_category")]
    for a in ("categories", "sub_categories"):
        deger = proje.get(a)
        alanlar += deger if isinstance(deger, list) else []
    parcalar = [str(x)[:PARCA_AZAMI] for x in alanlar if isinstance(x, str) and x.strip()]
    return (depo, list(dict.fromkeys(parcalar))) if depo else (None, [])


def kaynastir(listeler: Iterable[Sequence[str]], k: int = 10) -> list[str]:
    """Kaynak başına sıralı listelerin RRF kaynaşması (k = 10: tek listede üstte olan az
    cezalanır; deneyde 60'tan iyi). Eşitlikte ilk görünen önce."""
    puan: dict[str, float] = {}
    for liste in listeler:
        for sira, ad in enumerate(liste, 1):
            puan[ad] = puan.get(ad, 0.0) + rrf(sira, k)
    return sorted(puan, key=lambda ad: -puan[ad])
