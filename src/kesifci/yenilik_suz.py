"""Haftalık yenilik taramasının saf kuralları (I-394; G/Ç yok, `yenilik` çağırır): GitHub GraphQL
düğümünden aday, çöp eleme (nedeni sayılır), sıralama ve `[[yazilan]]` eşleşmesi. Sıra yıldızla
değil (sahip: "içerik, kalite, zaman ve güncelleme"): bağımsız kaynak sayısı × içerik × kalite ×
güncellik × yenilik; yıldız yalnız eşitlik bozar. Şişirilmiş yıldız kuralı genel ve açıklanabilir:
genç depoda günde `SISIK_GUNLUK`+ yıldız ve çatal, sürüm, konu izlerinden en az ikisi yok."""

import re
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.temel import Aday, depo_mu

GOVDE = (  # GraphQL depo alanları (`toplu.sorgu` gövdesi)
    "nameWithOwner description stargazerCount pushedAt createdAt isArchived isFork "
    "licenseInfo { spdxId } primaryLanguage { name } repositoryTopics(first: 10) { nodes { topic "
    "{ name } } } releases { totalCount } forkCount"
)
SISIK_GUNLUK, SISIK_YAS, CATAL_ORANI = 100, 180, 50  # yıldız/gün; gün; en çok yıldız/çatal
LISTE = re.compile(
    r"\b(awesome|curated list|list of|tutorials?|course|homework|assignments?|lecture|"
    r"cheat ?sheets?|roadmap|interview questions|study notes|exercises)\b",
    re.IGNORECASE,
)
LISTE_KONU = frozenset({"awesome", "awesome-list", "list", "tutorial", "course", "homework",
                        "education", "interview", "roadmap", "cheatsheet", "book"})  # fmt: skip


def _int(deger: object) -> int:
    return deger if isinstance(deger, int) and not isinstance(deger, bool) else 0


def _sayi(dugum: dict, ad: str) -> int:
    return _int((dugum.get(ad) or {}).get("totalCount"))


def aday(dugum: dict) -> Aday:
    """GraphQL depo düğümünden aday (eksik alan boş); depo adı biçim dışıysa `ValueError`."""
    if not depo_mu(ad := dugum.get("nameWithOwner")):
        raise ValueError("depo adı biçim dışı")
    aciklama = str(dugum.get("description") or "").strip()
    konular = [n["topic"]["name"] for n in (dugum.get("repositoryTopics") or {}).get("nodes", [])]
    return {
        "ad": ad,
        "link": f"https://github.com/{ad}",  # bağlantı yalnız doğrulanmış addan
        "aciklama": aciklama, "konular": konular, "metin": " ".join([ad, aciklama, *konular]),
        "yildiz": _int(dugum.get("stargazerCount")),
        "son_itme": str(dugum.get("pushedAt") or "")[:10],
        "dogum": str(dugum.get("createdAt") or "")[:10],
        "lisans": ((dugum.get("licenseInfo") or {}).get("spdxId")) or "yok",
        "dil": (dugum.get("primaryLanguage") or {}).get("name") or "",
        "arsiv": bool(dugum.get("isArchived")), "catal": bool(dugum.get("isFork")),
        "surum": _sayi(dugum, "releases"), "catal_sayisi": _int(dugum.get("forkCount")),
    }  # fmt: skip


def gun_once(tarih: str, bugun: date) -> int | None:
    """`tarih`ten (YYYY-AA-GG) bugüne gün; okunamazsa None."""
    try:
        return max(0, (bugun - date.fromisoformat(tarih)).days)
    except ValueError:
        return None


def catal_izi(a: Aday) -> bool:
    """Çatal sayısı yıldıza oranla kullanım izi taşıyor mu (her `CATAL_ORANI` yıldıza bir)."""
    return a["catal_sayisi"] * CATAL_ORANI >= a["yildiz"]


def sisik_mi(a: Aday, bugun: date) -> bool:
    """Genç (`SISIK_YAS` gün) depoda günde `SISIK_GUNLUK`+ yıldız ve şu izlerden en az ikisi yok:
    çatal (her `CATAL_ORANI` yıldıza en az bir), sürüm, konu."""
    yas = gun_once(a["dogum"], bugun)
    if yas is None or yas > SISIK_YAS or a["yildiz"] < SISIK_GUNLUK * max(yas, 1):
        return False
    return sum((not catal_izi(a), not a["surum"], not a["konular"])) >= 2


def liste_mi(a: Aday) -> bool:
    """Liste, ders ya da ödev deposu: adında ya da açıklamasında `LISTE` kalıbı (awesome-x de) ya
    da konusu `LISTE_KONU`'da."""
    return bool(LISTE.search(f"{a['ad']} {a['aciklama']}") or LISTE_KONU & set(a["konular"]))


def neden(a: Aday, bugun: date) -> str | None:
    """Eleme nedeni (ilk tutan) ya da None (kalır)."""
    kurallar = (
        ("çatal", a["catal"]), ("arşivli", a["arsiv"]), ("açıklamasız", not a["aciklama"]),
        ("lisanssız", a["lisans"] == "yok"),
        ("liste/ders deposu", liste_mi(a)),
        ("şişirilmiş yıldız şüphesi", sisik_mi(a, bugun)),
    )  # fmt: skip
    return next((ad for ad, tutar in kurallar if tutar), None)


def puan(a: Aday, kaynak: int, bugun: date) -> float:
    """Bağımsız kaynak × içerik (açıklama ≥ 5 sözcük, konu, dil) × kalite (bilinen lisans, sürüm,
    çatal izi) × güncellik (son itme: 30 gün 1, 180 gün 0,75, sonra 0,5) × yenilik (doğumdan 30
    güne dek 1, bir yaşta 0,5'e iner)."""
    icerik = (len(a["aciklama"].split()) >= 5, bool(a["konular"]), bool(a["dil"]))
    kalite = (a["lisans"] not in ("yok", "NOASSERTION"), a["surum"] > 0, catal_izi(a))
    itme, yas = gun_once(a["son_itme"], bugun), gun_once(a["dogum"], bugun)
    guncel = 0.5 if itme is None or itme > 180 else 0.75 if itme > 30 else 1.0
    yeni = 0.5 if yas is None else max(0.5, 1 - 0.5 * max(0, yas - 30) / 335)
    return ((1 + 0.5 * (kaynak - 1)) * (0.5 + 0.5 * sum(icerik) / 3)
            * (0.5 + 0.5 * sum(kalite) / 3) * guncel * yeni)  # fmt: skip


def sirala(adaylar: Iterable[Aday], bugun: date) -> list[Aday]:
    """Puana göre azalan (puan adayda), eşitlikte yıldız."""
    for a in adaylar:
        a["puan"] = round(puan(a, len(a["kaynak"]), bugun), 3)
    return sorted(adaylar, key=lambda a: (-a["puan"], -a["yildiz"]))


def _tam(a: Aday, kumeler: list[set[str]]) -> bool:
    adda = len(kumeler) > 1 or any(t in a["ad"].lower() for k in kumeler for t in k)
    return adda and siralama.ilgi(a, kumeler) == 1


def ilgilendiren(
    adaylar: Sequence[Aday], yazilanlar: Iterable[dict[str, Any]], sozluk: siralama.Sozluk
) -> list[dict[str, str]]:
    """`[[yazilan]]` saklı sorgusunun bütün terimleri adında, açıklamasında ya da konusunda geçen
    depo (tek terimli sorguda terim depo adında da geçmeli): `{yazilan, sorgu, ad, link}`."""
    bulunan = []
    for y in yazilanlar:
        for sorgu in y.get("aranan", []):
            kumeler = siralama.kumeler(sorgu, sozluk)
            bulunan += [{"yazilan": y["ad"], "sorgu": sorgu, "ad": a["ad"], "link": a["link"]}
                        for a in adaylar if kumeler and _tam(a, kumeler)]  # fmt: skip
    return list({b["ad"]: b for b in bulunan}.values())
