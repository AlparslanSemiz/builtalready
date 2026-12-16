"""İhtiyaç metni (başka ellerin yazdığı tarifler: awesome madde ve kategorisi, tldr tanım ve örnek
cümleleri, Debian uzun paket açıklaması) için saf ayrıştırma. Girdi indirilmiş,
güvenilmeyen veridir: yalnız metin olarak ayrıştırılır, depo adı `REPO_ADI` ile doğrulanır.
Eşleme ada göre değil, bağlantıdaki `github.com/sahip/ad` iledir; tldr'de bağlantı yoksa yalnız
tek anlamlı Debian ikilisi ya da Homebrew formül adı. Kaynaştırma `siralama.kaynastir`'dadır."""

import re
from collections.abc import Iterator, Sequence
from typing import Any

from omurga.kesif._dis import kaynaklar
from omurga.kesif.kurallar.temel import REPO_ADI

ADRES = re.compile(r"[^\s<>()\[\]\"']*github\.com[^\s<>()\[\]\"']*", re.IGNORECASE)
SAHTE = frozenset({"sponsors", "orgs", "topics", "features", "marketplace", "apps", "about"})
TLDR_YOLU = re.compile(r"pages\.en/[a-z0-9_-]+/([A-Za-z0-9_+.-]+)\.md")
PARCA_AZAMI = 2000  # tek tarif parçası (karakter); depo × kaynak toplamı kurucuda sınırlı


def github_adi(url: object) -> str | None:
    """Metindeki ilk GitHub depo adresi (gerçek host: `kaynaklar.github_deposu`) → küçük harfli
    "sahip/ad"; yoksa, GitHub'ın kendi sayfasıysa ya da geçersizse None."""
    for parca in ADRES.findall(url) if isinstance(url, str) else []:
        ad = (kaynaklar.github_deposu(parca) or "").lower()
        if ad and ad.split("/")[0] not in SAHTE and REPO_ADI.fullmatch(ad):
            return ad
    return None


def paragraflar(metin: str) -> Iterator[dict[str, str]]:
    """Debian denetim dosyası paragrafları: {alan: değer}; devam satırları alt satırla birleşir."""
    for blok in metin.split("\n\n"):
        alan, parcalar = "", {}  # alan → satır listesi: birleştirme sonda (doğrusal)
        for satir in blok.splitlines():
            if satir[:1] in {" ", "\t"} and alan:
                parcalar[alan].append(satir[1:])
            elif ":" in satir:
                alan, _, deger = satir.partition(":")
                parcalar[alan] = [deger.strip()]
        if parcalar:
            yield {a: "\n".join(p) for a, p in parcalar.items()}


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
