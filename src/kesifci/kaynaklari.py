"""once-var-mi'nin dış kaynak okumaları (ağ; `omurga/kesif/once_var_mi.py` çağırır): GitHub araması
(sorgu varyantlarıyla), Hacker News, npm, crates.io, isteğe bağlı sahibin yıldızları; aday
zenginleştirmesi: GitHub repo, ecosyste.ms (paket: son sürüm, indirme, bağımlı; awesome: kaç liste
bölümünde), deps.dev Scorecard. Her çağrı `omurga.ag` üzerinden (paketin dış kapısı `_dis`;
yalnız https, anahtarsız, `gh` liste argümanıyla); hata `Taranamadi`, değer uydurulmaz. Saf eşleme
`omurga/kesif/kurallar/`."""

import functools
import urllib.parse
from collections.abc import Iterable, Sequence
from typing import Any

from omurga.kesif._dis import (
    BICIM_HATASI,
    Taranamadi,
    Uygulanamaz,
    getir,
    json_oku,
    sema,
    toml_oku,
)
from omurga.kesif.kurallar import siralama, temel
from omurga.kesif.onbellek import github

SOZLUK = "omurga/kesif/sozluk.toml"
GITHUB_AZAMI, HN_AZAMI, PAKET_AZAMI, ZENGIN_AZAMI, SCORECARD_AZAMI = 10, 10, 10, 15, 5
README_AZAMI, PAKET_METNI = 10, 64  # npm arama metni en çok 64 karakter (400 ERR_TEXT_LENGTH)
EKOSISTEM_AZAMI, YILDIZ_SAYFA, YILDIZ_AZAMI = 20, 30, 5
EKOSISTEM = {
    "Python": "pypi",
    "JavaScript": "npm",
    "TypeScript": "npm",
    "Rust": "cargo",
    "Go": "go",
}
ECO = "https://packages.ecosyste.ms/api/v1/packages/lookup?"
ECO_SIRA = (
    "per_page=1&sort=downloads&order=desc"  # yalnız en çok indirilen (tam liste 80 MB olabilir)
)
AWESOME = "https://awesome.ecosyste.ms/api/v1/projects/lookup?"
HATA = (Taranamadi, *BICIM_HATASI)


@functools.cache
def sozluk() -> siralama.Sozluk:
    """Sorgu genişletme sözlüğü (`SOZLUK`; repo içi, şemalı)."""
    veri = toml_oku(SOZLUK)
    if sorunlar := sema.denetleyici("kesif_sozluk")(veri):
        raise SystemExit(f"once-var-mi: {SOZLUK} şemaya uymuyor: {sorunlar}")
    return veri


def github_ara(
    sorgu: str, guclu: Sequence[tuple[str, str]] = ()
) -> tuple[list[temel.Aday], list[str]]:
    """GitHub repo araması varyantlarla (`siralama.varyantlar`); her varyanttaki sırası adayın
    `rrf`'sine eklenir (`siralama.rrf`). (adaylar, taranamayan varyantlar); hiçbiri taranamazsa
    `Taranamadi`."""
    adaylar, hatalar = {}, []
    for q, sira in siralama.varyantlar(sorgu, sozluk(), guclu=guclu):
        parametre = {"q": q, "per_page": GITHUB_AZAMI} | ({"sort": sira} if sira else {})
        try:
            bulunan = json_oku(github("search/repositories", parametre)).get("items", [])
            for sira_no, r in enumerate(bulunan, 1):
                a = adaylar.setdefault(r["full_name"].lower(), temel.aday_repodan(r) | {"rrf": 0.0})
                a["rrf"] += siralama.rrf(sira_no)
                a["readme"] = a.get("readme") or siralama.README in q
        except Uygulanamaz:
            continue  # GitHub bu varyantı kabul etmedi (422): varyant uygulanamaz, eksik değil
        except HATA as hata:
            hatalar.append(f"{q}: {hata}")
    if hatalar and not adaylar:
        raise Taranamadi("; ".join(hatalar)[:300])
    return list(adaylar.values()), hatalar


def komsu_ara(sorgu: str, konu: str) -> list[temel.Aday]:
    """Komşu konuyla ikinci tur (`topic:<konu>`, yıldıza göre, sorgunun dil süzgeciyle; I-397)."""
    _, dil = siralama.terimler(sorgu, sozluk())
    q = f"topic:{konu}" + (f" language:{dil}" if dil else "")
    bulunan = json_oku(
        github("search/repositories", {"q": q, "per_page": GITHUB_AZAMI, "sort": "stars"})
    )
    return [
        temel.aday_repodan(r) | {"rrf": siralama.rrf(n)}
        for n, r in enumerate(bulunan.get("items", []), 1)
    ]


def hn_ara(sorgu: str) -> list[temel.Aday]:
    """Hacker News (Algolia): yalnız GitHub deposuna bağlanan, başlığında sorgu terimi geçenler."""
    terimler, _ = siralama.terimler(sorgu, sozluk())
    adres = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
        {"query": " ".join(terimler) or sorgu, "tags": "story", "hitsPerPage": HN_AZAMI}
    )
    kumeler, adaylar = siralama.kumeler(sorgu, sozluk()), []
    for h in json_oku(getir(adres)).get("hits", []):
        if siralama.hn_uygun(h.get("title") or "", h.get("url"), kumeler):
            aday = temel.aday_linkten(h["title"], h["url"])
            aday["hn"] = f"{h.get('points', '?')} puan"
            adaylar.append(aday)
    return adaylar


def paket_ara(sorgu: str, kayit: str) -> list[temel.Aday]:
    """npm ya da crates.io araması (dil süzgeci başka dilse bakılmaz: boş)."""
    terimler, dil = siralama.terimler(sorgu, sozluk())
    metin = urllib.parse.quote(siralama.sigdir(terimler or [sorgu], PAKET_METNI))
    if kayit == "npm":
        if dil not in (None, "javascript", "typescript"):
            return []
        adres = f"https://registry.npmjs.org/-/v1/search?text={metin}&size={PAKET_AZAMI}"
        adaylar = [temel.npm_adayi(o) for o in json_oku(getir(adres)).get("objects", [])]
    elif dil not in (None, "rust"):
        return []
    else:
        adres = f"https://crates.io/api/v1/crates?q={metin}&per_page={PAKET_AZAMI}"
        adaylar = [temel.crate_adayi(c) for c in json_oku(getir(adres)).get("crates", [])]
    return [a | {"rrf": siralama.rrf(n)} for n, a in enumerate(adaylar, 1)]


@functools.cache
def yildizlar() -> tuple[temel.Aday, ...]:
    """Sahibin GitHub yıldızları (`gh` kimliğiyle; sayfalı, en çok `YILDIZ_SAYFA` × 100)."""
    hepsi = []
    for sayfa in range(1, YILDIZ_SAYFA + 1):
        parca = json_oku(github("user/starred", {"per_page": 100, "page": sayfa}), tur=list)
        hepsi += [temel.aday_repodan(r) for r in parca]
        if len(parca) < 100:
            break
    return tuple(hepsi)


def yildizli_ara(sorgu: str) -> list[temel.Aday]:
    """Yıldızlı depolardan terimlerin en az üçte ikisi adında/açıklamasında/konusunda geçenler."""
    kumeler = siralama.kumeler(sorgu, sozluk())
    uyan = [a for a in yildizlar() if siralama.ilgi(a, kumeler) >= 2 / 3]
    uyan.sort(key=lambda a: -siralama.ilgi(a, kumeler))
    return [dict(a, kaynak=[]) for a in uyan[:YILDIZ_AZAMI]]


def zenginlestir(adaylar: dict[str, temel.Aday], taranamadi: dict[str, str]) -> None:
    """Listeden, HN'den ya da paketten gelen GitHub reposunun ölçülerini repo uç noktasından."""
    eksik = [
        a for a in adaylar.values() if a["yildiz"] == "?" and temel.REPO_ADI.fullmatch(a["ad"])
    ]
    for a in eksik[:ZENGIN_AZAMI]:
        try:
            dolu = temel.aday_repodan(json_oku(github(f"repos/{a['ad']}")))
            a.update({k: v for k, v in dolu.items() if k not in ("kaynak", "scorecard", "metin")})
            a["metin"] = f"{dolu['metin']} {a.get('metin') or ''}"
        except HATA as hata:
            taranamadi[f"repos/{a['ad']}"] = str(hata)


def readme_oku(
    adaylar: dict[str, temel.Aday], kumeler: Sequence[set[str]], taranamadi: dict[str, str]
) -> None:
    """README'de eşleşip adında, açıklamasında, konusunda terimin hepsi geçmeyen adayların (en
    yıldızlı `README_AZAMI`) README girişini `readme_giris`'e yazar: kendini README'de anlatan
    araç (ilgi). Güvenilmeyen metindir: yalnız ilgi hesabında kullanılır, çıktıya girmez."""
    eksik = [a for a in adaylar.values() if a.get("readme") and siralama.ilgi(a, kumeler) < 1]
    eksik.sort(key=lambda a: -a["yildiz"] if isinstance(a["yildiz"], int) else 0)
    for a in eksik[:README_AZAMI]:
        try:
            a["readme_giris"] = temel.readme_girisi(github(f"repos/{a['ad']}/readme", ham=True))
        except HATA as hata:
            taranamadi[f"repos/{a['ad']}/readme"] = str(hata)[:120]


def _eco(adres: str, tur: type = dict) -> Any:  # JSON gövdesi
    """ecosyste.ms okuması; 404 (kayıt yok) None'dır, başka hata `Taranamadi`."""
    try:
        return json_oku(getir(adres), tur=tur)
    except Taranamadi as hata:
        if "404" in str(hata):
            return None
        raise


def ekosistem(adaylar: Iterable[temel.Aday], taranamadi: dict[str, str]) -> None:
    """İlk `EKOSISTEM_AZAMI` GitHub adayına ecosyste.ms: dilinin en çok indirilen paketinden son
    sürüm, indirme, bağımlı; awesome listelerinde kaç bölümde. Hata aday başına not olur; üç
    hatadan sonra durur (kaynak düşmüş sayılır)."""
    hatalar = 0
    for a in [a for a in adaylar if isinstance(a["yildiz"], int)][:EKOSISTEM_AZAMI]:
        depo = urllib.parse.urlencode({"repository_url": f"https://github.com/{a['ad']}"})
        try:
            if a.get("dil") in EKOSISTEM:
                adres = f"{ECO}{depo}&ecosystem={EKOSISTEM[a['dil']]}&{ECO_SIRA}"
                ozet = temel.paket_ozeti(_eco(adres, tur=list) or [])
                a.update(ozet | ({"eko": EKOSISTEM[a["dil"]]} if ozet else {}))
            proje = _eco(AWESOME + urllib.parse.urlencode({"url": a["link"]}))
            if proje is not None:
                a["awesome"] = len(set(proje.get("categories") or []))
        except HATA as hata:
            taranamadi[f"ecosyste.ms/{a['ad']}"] = str(hata)[:120]
            hatalar += 1
            if hatalar == 3:
                return


def scorecard(repo: str) -> str:
    """deps.dev proje kaydındaki OpenSSF Scorecard puanı; kayıt yoksa "yok"."""
    try:
        proje = urllib.parse.quote(f"github.com/{repo}", safe="")
        veri = json_oku(getir(f"https://api.deps.dev/v3/projects/{proje}"))
    except Taranamadi as hata:
        if "404" in str(hata):
            return "yok"
        raise
    puan = (veri.get("scorecard") or {}).get("overallScore")
    return "yok" if puan is None else str(puan)


def puanla(adaylar: Iterable[temel.Aday], bakilan: list[str], taranamadi: dict[str, str]) -> None:
    """Sıradaki ilk GitHub adaylarına deps.dev Scorecard puanı."""
    repolar = [a for a in adaylar if isinstance(a["yildiz"], int)]
    if not repolar:
        return  # bakılacak aday yok: deps.dev "bakıldı" sayılmaz
    try:
        for a in repolar[:SCORECARD_AZAMI]:
            a["scorecard"] = scorecard(a["ad"])
        bakilan.append("deps.dev")
    except HATA as hata:
        taranamadi["deps.dev"] = str(hata)
