"""Web aramalı aday üreticisinin saf süzgeci (`omurga/kesif/web.py`): modelin şemaya uymuş çıktısı
güvenilmeyen veridir. Kaynağı (https adresi) olmayan aday alınmaz; ad biçimi kayda göre sınanır
(GitHub `sahip/ad`, paket adı); metin `temizle`'den geçer; gerekçe kısa, tek satır, bağlantı ve
kod karakterleri atılmış "modelin sözü"dür (hiçbir bağlantı izlenmez, hiçbir metin çalıştırılmaz).
Tablo bölümü de burada (web'den gelenler ayrı görünür)."""

import re
from collections import Counter
from typing import Any

from omurga.kesif.kurallar.siralama import rrf_sirasi
from omurga.kesif.kurallar.temel import REPO_ADI, hucre, temizle

WebAday = dict[str, Any]  # ad, kayit, urller, gerekce (+ doğrulamadan sonra: bayrak, aday)
PAKET_ADI = re.compile(r"@?[a-z0-9][\w.-]*(?:/[\w.-]+)*", re.IGNORECASE)
KOD = re.compile(r"\w+://\S*|\bwww\.\S*|[`$<>{}\[\]\\|;]")  # bağlantı ve kod karakterleri
GEREKCE_AZAMI, URL_AZAMI, AD_AZAMI = 120, 3, 100
URL = re.compile(r"https://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?:[/?#]\S*)?")
KAYITLAR = ("github", "pypi", "npm", "crates", "go", "other")


def _url(ham: object) -> str | None:
    """Yalnız kimliksiz, portsuz `https://` adresi (görüldüğü yer); öteki her biçim None."""
    metin = temizle(ham).strip() if isinstance(ham, str) else ""
    return metin if URL.fullmatch(metin) else None


def _ad(ham: object, kayit: str) -> str | None:
    """Kayda uygun ad: GitHub `sahip/ad`; paket adı (npm kapsamlı `@k/ad`, Go modül yolu dahil)."""
    if not isinstance(ham, str):
        return None
    ad = temizle(ham).strip().removeprefix("https://github.com/").strip("/")
    if kayit == "github":
        return ad if REPO_ADI.fullmatch(ad) else None
    return ad if PAKET_ADI.fullmatch(ad) and len(ad) <= AD_AZAMI else None


def _gerekce(ham: object) -> str:
    """Modelin sözü (doğrulanmadı): bağlantı ve kod karakterleri atılmış, tek satır, en çok
    `GEREKCE_AZAMI` harf (kara liste yok: süzgeç biçimseldir, metin veri olarak kalır)."""
    return " ".join(KOD.sub(" ", temizle(ham)).split())[:GEREKCE_AZAMI]


def coz(veri: dict[str, Any]) -> tuple[list[WebAday], dict[str, int]]:
    """Şemaya uymuş model çıktısından adaylar (aynı ad birleşir, adresler birleşir) ve düşen
    sayaçları: `kaynaksiz` (geçerli https adresi yok), `bicim` (ad kayda uymuyor)."""
    sayac = {"kaynaksiz": 0, "bicim": 0}
    adaylar: dict[str, WebAday] = {}
    for oge in veri.get("candidates", []):
        kayit = oge.get("registry") if oge.get("registry") in KAYITLAR else "other"
        urller = [u for u in map(_url, oge.get("seen_at") or []) if u]
        if not urller:
            sayac["kaynaksiz"] += 1
            continue
        if (ad := _ad(oge.get("name"), kayit)) is None:
            sayac["bicim"] += 1
            continue
        var = adaylar.setdefault(
            ad.lower(),
            {"ad": ad, "kayit": kayit, "urller": [], "gerekce": _gerekce(oge.get("why"))},
        )
        var["urller"] = list(dict.fromkeys([*var["urller"], *urller]))[:URL_AZAMI]
    return list(adaylar.values()), sayac


def birlestir(*listeler: list[WebAday]) -> list[WebAday]:
    """Ailelerin adayları tek listede: aynı ad bir kez (adresler birleşir); daha çok listede
    (ailede) görünen öne, eşitlerde RRF sırası (`siralama.rrf_sirasi`; tek liste olduğu gibi)."""
    sonuc: dict[str, WebAday] = {}
    sayi: Counter[str] = Counter()
    for liste in listeler:
        for a in liste:
            sayi[anahtar := a["ad"].lower()] += 1
            var = sonuc.setdefault(anahtar, dict(a))
            var["urller"] = list(dict.fromkeys([*var["urller"], *a["urller"]]))[:URL_AZAMI]
    sira = rrf_sirasi([[a["ad"].lower() for a in liste] for liste in listeler])
    return [sonuc[k] for k in sorted(sira, key=lambda k: -sayi[k])]


def tablo_bolumu(web: dict[str, Any]) -> str:
    """Ürün tablosunun altına: web'den gelen doğrulanmış adaylar, gördüğü adres ve bayrakları."""
    satirlar = [
        f"| {hucre(a['ad'])} | {hucre(', '.join(a['urller']))} | {hucre(a.get('gerekce') or '-')} "
        f"| {hucre(', '.join(a.get('bayrak', [])) or '-')} |"
        for a in web["adaylar"]
    ]
    baslik = f"Web'den gelen adaylar ({hucre(web['not'])})"  # not: cevap veren aile
    if not satirlar:
        return f"{baslik}: doğrulanmış aday yok"
    sutunlar = "| aday | görüldüğü yer | modelin sözü (doğrulanmadı) | not |"
    return "\n".join([baslik, "", sutunlar, "|---|---|---|---|", *satirlar])
