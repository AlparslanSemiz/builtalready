"""Web aramalı aday üreticisinin saf süzgeci (`omurga/kesif/web.py`): modelin şemaya uymuş çıktısı
güvenilmeyen veridir. Kaynağı (https adresi) olmayan aday alınmaz; ad biçimi kayda göre sınanır
(GitHub `sahip/ad`, paket adı); metin `temizle`'den geçer, talimat ya da komut benzeri gerekçe
atılır (hiçbir bağlantı izlenmez, hiçbir metin çalıştırılmaz). Aynı aday birden çok bağımsız
sitede görüldüyse sayısı tutulur. Tablo bölümü de burada (web'den gelenler ayrı görünür)."""

import re
from typing import Any

from omurga.kesif.kurallar.temel import REPO_ADI, hucre, temizle

WebAday = dict[str, Any]  # ad, kayit, urller, gerekce (+ doğrulamadan sonra: bayrak, aday)
PAKET_ADI = re.compile(r"@?[a-z0-9][\w.-]*(?:/[\w.-]+)*", re.IGNORECASE)
TALIMAT = re.compile(
    r"`|\$\(|\b(?:ignore|disregard)\b.{0,30}\binstruction|\b(?:sudo|curl|wget|rm -rf|pip install"
    r"|npm i|bash|sh -c)\b|<\s*script",
    re.IGNORECASE,
)
GEREKCE_AZAMI, URL_AZAMI, AD_AZAMI = 200, 3, 100
URL = re.compile(r"https://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?:[/?#]\S*)?")
KAYITLAR = ("github", "pypi", "npm", "crates", "go", "other")


def _url(ham: object) -> str | None:
    """Yalnız kimliksiz, portsuz `https://` adresi (görüldüğü yer); öteki her biçim None."""
    metin = temizle(ham).strip() if isinstance(ham, str) else ""
    return metin if URL.fullmatch(metin) else None


def site(url: str) -> str:
    """Bağımsızlık ölçüsü: `www.` atılmış ana makine adı (küçük harf)."""
    m = URL.fullmatch(url)
    return m.group(1).lower().removeprefix("www.") if m else ""


def _ad(ham: object, kayit: str) -> str | None:
    """Kayda uygun ad: GitHub `sahip/ad`; paket adı (npm kapsamlı `@k/ad`, Go modül yolu dahil)."""
    if not isinstance(ham, str):
        return None
    ad = temizle(ham).strip().removeprefix("https://github.com/").strip("/")
    if kayit == "github":
        return ad if REPO_ADI.fullmatch(ad) else None
    return ad if PAKET_ADI.fullmatch(ad) and len(ad) <= AD_AZAMI else None


def _gerekce(ham: object) -> str:
    metin = " ".join(temizle(ham).split())[:GEREKCE_AZAMI]
    return "" if TALIMAT.search(metin) else metin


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
    """Turların adayları ilk görünüş sırasıyla; aynı adın adresleri birleşir."""
    sonuc: dict[str, WebAday] = {}
    for liste in listeler:
        for a in liste:
            var = sonuc.setdefault(a["ad"].lower(), dict(a))
            if var is not a:
                var["urller"] = list(dict.fromkeys([*var["urller"], *a["urller"]]))[:URL_AZAMI]
    return list(sonuc.values())


def bagimsiz(a: WebAday) -> int:
    """Adayın görüldüğü bağımsız site sayısı (kendi deposu da bir sitedir)."""
    return len({site(u) for u in a["urller"]})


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
    return "\n".join([baslik, "", "| aday | görüldüğü yer | gerekçe | not |", "|---|---|---|---|",
                      *satirlar])  # fmt: skip
