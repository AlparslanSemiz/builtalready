"""Sınavın koşul ve hüküm ölçüsü (saf; tur 10 T5): soru dosyasındaki isteğe bağlı alanlar
(`ihlal`, `yakin`: "owner/name: neden" dizeleri; `not = "belirsiz"`; `amac`:
insan yazımı belirtim, kâhin kolu) denetlenir, yalnız verilenler taşınır. Kip başına: koşulu
çiğneyen depo ilk 3'te mi (`ihlal_ilk3`), "yok" sorusunda yakın ama uymayan depo ilk 3'te mi
(`yakin_ilk3`) ve hakem hükmünün dağılımı (aracı olan soruda `kullan`, `dogrula`, yanlış
`guclu-aday-yok`, `belirsiz` ve kabul edilen aracın etiketi; "yok" sorusunda doğru
`guclu-aday-yok`, `dogrula`, yanlış `kullan`; `parca` ikisinde de ayrı sütun), hakemi düşen
soru; `not = "belirsiz"` sorular ayrı satır, öteki paydalara girmez.
Metin ve ad yazılmaz."""

import re
from collections import Counter
from typing import Any

from omurga.kesif.kurallar.temel import hucre

DEPOLU = re.compile(r"^([\w.-]+/[\w.-]+): \S")  # "owner/name: neden"
LISTELER = ("ihlal", "yakin")


def alanlar(no: int, soru: dict[str, Any]) -> dict[str, Any]:
    """Sorunun isteğe bağlı alanları denetlenmiş (biçim dışıysa `ValueError`, ileti metin
    taşımaz): listeler depo adı kümesine (küçük harf) çevrilir; `amac` olduğu gibi taşınır
    (şema denetimi `sinav._amaclar`; biçim dışıysa yalnız o soru kâhinde ölçülemez)."""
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
    sonuc |= {"belirsiz": not_ == "belirsiz", "amac": soru.get("amac")}
    return {a: d for a, d in sonuc.items() if d not in (None, [], False)}  # yalnız verilenler


def olcum_ekleri(soru: dict[str, Any], sonuc: dict[str, Any], eksik: bool) -> dict[str, Any]:
    """Tek ölçümün koşul ekleri: ilk 3'te ihlal ve yakın depo (soru listesi boşsa ya da ölçüm
    eksikse None), hakem hükmü (hakem yoksa None), hakem düştü mü ve kabul edilen ilk aracın
    hakem etiketi (yargılanmadıysa None)."""
    ilk3 = {str(a["ad"]).lower() for a in sonuc["adaylar"][:3]}

    def var(alan: str) -> bool | None:
        return None if eksik or not soru.get(alan) else bool(ilk3 & set(soru[alan]))

    hakem = sonuc.get("hakem") or {}
    etiket = {str(ad).lower(): e for ad, e in (hakem.get("etiketler") or {}).items()}
    kabul = next((etiket[k.lower()] for k in soru.get("kabul") or [] if k.lower() in etiket), None)
    return {"ihlal_ilk3": var("ihlal"), "yakin_ilk3": var("yakin"), "hukum": hakem.get("hukum"),
            "hakem_dustu": "hakem" in sonuc and not hakem.get("hukum"), "kabul_etiket": kabul,
            "belirsiz": bool(soru.get("belirsiz"))}  # fmt: skip


def sayilar(grup: list[dict[str, Any]]) -> dict[str, Any]:
    """Kipin koşul sayıları (ölçülemeyen ölçüm hiçbir paydaya girmez)."""
    olculen = [o for o in grup if o["durum"] != "olculemedi"]
    asil = [o for o in olculen if not o.get("belirsiz")]

    def oran(alan: str) -> dict[str, int]:
        var = [o[alan] for o in asil if o.get(alan) is not None]
        return {"n": len(var), "ilk3": sum(var)}

    def dagilim(secilen: list[dict[str, Any]], alan: str = "hukum") -> dict[str, int]:
        return dict(Counter(str(o[alan]) for o in secilen if o.get(alan)))

    arac = [o for o in asil if not o["yok"]]
    return {
        "ihlal": oran("ihlal_ilk3"),
        "yakin": oran("yakin_ilk3"),
        "hukum_arac": dagilim(arac),
        "kabul_etiket": dagilim(arac, "kabul_etiket"),
        "hukum_yok": dagilim([o for o in asil if o["yok"]]),
        "hukum_belirsiz_not": dagilim([o for o in olculen if o.get("belirsiz")]),
        "hakem_dustu": sum(bool(o.get("hakem_dustu")) for o in olculen),
    }


ALANLAR = ("hukum_arac", "hukum_yok", "hukum_belirsiz_not", "hakem_dustu")
BASLIK = ("| kip | ihlal ilk 3 | yakın ilk 3 (yok) | aracı olan: kullan / doğrula / yanlış güçlü "
          "aday yok / belirsiz / hükümlü | kabul edilenin etiketi | yok: doğru güçlü aday yok / "
          "doğrula / yanlış kullan / hükümlü | parça: aracı olan / yok | hakemi düşen | "
          "not=belirsiz |")  # fmt: skip


def tablo(simdi: dict[str, dict[str, Any]]) -> str:
    """Kip başına koşul ve hüküm tablosu; hiçbir kipte veri yoksa boş."""
    satirlar = []
    for kip, s in simdi.items():
        k = s.get("kosul") or {}
        if not any(k.get(a, {}).get("n") for a in ("ihlal", "yakin")) and not any(
            k.get(a) for a in ALANLAR
        ):
            continue
        arac, yok = k["hukum_arac"], k["hukum_yok"]
        hucreler = [
            f"{k['ihlal']['ilk3']}/{k['ihlal']['n']}",
            f"{k['yakin']['ilk3']}/{k['yakin']['n']}",
            " / ".join(str(arac.get(h, 0)) for h in ("kullan", "dogrula", "guclu-aday-yok",
                                                      "belirsiz")) + f" / {sum(arac.values())}",
            _dagilim(k["kabul_etiket"]),
            " / ".join(str(yok.get(h, 0)) for h in ("guclu-aday-yok", "dogrula", "kullan"))
            + f" / {sum(yok.values())}",
            f"{arac.get('parca', 0)} / {yok.get('parca', 0)}",
            str(k["hakem_dustu"]),
            _dagilim(k["hukum_belirsiz_not"]),
        ]  # fmt: skip
        satirlar.append(f"| {hucre(kip)} | " + " | ".join(hucreler) + " |")
    if not satirlar:
        return ""
    return "Koşul ve hüküm:\n\n" + "\n".join([BASLIK, "|---" * 9 + "|", *satirlar])


def _dagilim(d: dict[str, int]) -> str:
    return ", ".join(f"{h} {n}" for h, n in sorted(d.items())) or "-"
