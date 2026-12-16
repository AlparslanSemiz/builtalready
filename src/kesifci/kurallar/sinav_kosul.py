"""Sınavın koşul ve hüküm ölçüsü (saf; tur 10 T5): soru dosyasındaki isteğe bağlı alanlar
(`ihlal`, `yakin`: "owner/name: neden" dizeleri; `not = "belirsiz"`; `kosul`, `tip`; `amac`:
insan yazımı belirtim, kâhin kolu) denetlenir, yalnız verilenler taşınır. Kip başına: koşulu
çiğneyen depo ilk 3'te mi (`ihlal_ilk3`), "yok" sorusunda yakın ama uymayan depo ilk 3'te mi
(`yakin_ilk3`) ve hakem hükmünün dağılımı (aracı olan soruda yanlış `hicbiri`/`belirsiz`, "yok"
sorusunda doğru `hicbiri`); `not = "belirsiz"` sorular ayrı satır, öteki paydalara girmez.
Metin ve ad yazılmaz."""

import re
from collections import Counter
from typing import Any

from omurga.kesif.kurallar.temel import hucre

DEPOLU = re.compile(r"^([\w.-]+/[\w.-]+): \S")  # "owner/name: neden"
LISTELER, METINLER = ("ihlal", "yakin"), ("kosul", "tip")


def alanlar(no: int, soru: dict[str, Any]) -> dict[str, Any]:
    """Sorunun isteğe bağlı alanları denetlenmiş (biçim dışıysa `ValueError`, ileti metin
    taşımaz): listeler depo adı kümesine (küçük harf) çevrilir; `amac` nesne olarak taşınır
    (şema denetimi `sinav._oku`)."""
    sonuc: dict[str, Any] = {}
    for alan in LISTELER:
        deger = soru.get(alan) or []
        deger = deger if isinstance(deger, list) else [None]
        adlar = [m[1].lower() for d in deger if isinstance(d, str) and (m := DEPOLU.match(d))]
        if len(adlar) != len(deger):
            raise ValueError(f'soru {no}: {alan} "owner/name: neden" dize listesi değil')
        sonuc[alan] = sorted(set(adlar))
    if (not_ := soru.get("not")) not in (None, "belirsiz"):
        raise ValueError(f'soru {no}: not yalnız "belirsiz" olabilir')
    for alan in METINLER:
        deger = soru.get(alan)
        if deger is not None and not (
            isinstance(deger, str)
            or (isinstance(deger, list) and all(isinstance(d, str) for d in deger))
        ):
            raise ValueError(f"soru {no}: {alan} dize ya da dize listesi değil")
        sonuc[alan] = deger
    if (amac := soru.get("amac")) is not None and not isinstance(amac, dict):
        raise ValueError(f"soru {no}: amac tablo değil")
    sonuc |= {"belirsiz": not_ == "belirsiz", "amac": amac}
    return {a: d for a, d in sonuc.items() if d not in (None, [], False)}  # yalnız verilenler


def olcum_ekleri(soru: dict[str, Any], sonuc: dict[str, Any], eksik: bool) -> dict[str, Any]:
    """Tek ölçümün koşul ekleri: ilk 3'te ihlal ve yakın depo (soru listesi boşsa ya da ölçüm
    eksikse None) ve hakem hükmü (hakem yoksa None)."""
    ilk3 = {str(a["ad"]).lower() for a in sonuc["adaylar"][:3]}

    def var(alan: str) -> bool | None:
        return None if eksik or not soru.get(alan) else bool(ilk3 & set(soru[alan]))

    hukum = (sonuc.get("hakem") or {}).get("hukum")
    return {"ihlal_ilk3": var("ihlal"), "yakin_ilk3": var("yakin"), "hukum": hukum,
            "belirsiz": bool(soru.get("belirsiz"))}  # fmt: skip


def sayilar(grup: list[dict[str, Any]]) -> dict[str, Any]:
    """Kipin koşul sayıları (ölçülemeyen ölçüm hiçbir paydaya girmez)."""
    olculen = [o for o in grup if o["durum"] != "olculemedi"]
    asil = [o for o in olculen if not o.get("belirsiz")]

    def oran(alan: str) -> dict[str, int]:
        var = [o[alan] for o in asil if o.get(alan) is not None]
        return {"n": len(var), "ilk3": sum(var)}

    def dagilim(secilen: list[dict[str, Any]]) -> dict[str, int]:
        return dict(Counter(str(o["hukum"]) for o in secilen if o.get("hukum")))

    return {
        "ihlal": oran("ihlal_ilk3"),
        "yakin": oran("yakin_ilk3"),
        "hukum_arac": dagilim([o for o in asil if not o["yok"]]),
        "hukum_yok": dagilim([o for o in asil if o["yok"]]),
        "hukum_belirsiz_not": dagilim([o for o in olculen if o.get("belirsiz")]),
    }


def tablo(simdi: dict[str, dict[str, Any]]) -> str:
    """Kip başına koşul ve hüküm tablosu; hiçbir kipte veri yoksa boş."""
    satirlar = []
    for kip, s in simdi.items():
        k = s.get("kosul") or {}
        if not any(k.get(a, {}).get("n") for a in ("ihlal", "yakin")) and not any(
            k.get(a) for a in ("hukum_arac", "hukum_yok", "hukum_belirsiz_not")
        ):
            continue
        arac, yok = k["hukum_arac"], k["hukum_yok"]
        hucreler = [
            f"{k['ihlal']['ilk3']}/{k['ihlal']['n']}",
            f"{k['yakin']['ilk3']}/{k['yakin']['n']}",
            f"{arac.get('hicbiri', 0)} / {arac.get('belirsiz', 0)} / {sum(arac.values())}",
            f"{yok.get('hicbiri', 0)}/{sum(yok.values())}",
            _dagilim(k["hukum_belirsiz_not"]),
        ]
        satirlar.append(f"| {hucre(kip)} | " + " | ".join(hucreler) + " |")
    if not satirlar:
        return ""
    baslik = ("| kip | ihlal ilk 3 | yakın ilk 3 (yok) | aracı olan: yanlış hiçbiri / belirsiz "
              "/ hükümlü | yok: doğru hiçbiri | not=belirsiz |")  # fmt: skip
    return "Koşul ve hüküm:\n\n" + "\n".join([baslik, "|---|---|---|---|---|---|", *satirlar])


def _dagilim(d: dict[str, int]) -> str:
    return ", ".join(f"{h} {n}" for h, n in sorted(d.items())) or "-"
