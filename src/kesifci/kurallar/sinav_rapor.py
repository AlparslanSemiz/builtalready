"""Kalıcı sınavın Markdown tabloları (saf; `once-var-mi --sinav`): kip başına özet (payda `n − ö`,
Wilson %95 aralığı, MRR@10, önceki koşuyla fark), eşli karşılaştırma (kesin McNemar), yıldız katmanı
dökümü, "hazır araç yok" soruları ve soru tablosu. Metin ve depo adı taşımaz."""

from typing import Any

from omurga.kesif.kurallar import sinav
from omurga.kesif.kurallar.istatistik import mcnemar, wilson
from omurga.kesif.kurallar.temel import hucre as temiz

Sayilar = dict[str, dict[str, Any]]


def _oran(x: int, n: int, o: int) -> str:
    payda = f"{n}" if not o else f"({n}−{o})"
    alt, ust = wilson(x, n - o)
    return f"{x}/{payda} [{alt:.2f}-{ust:.2f}]"


def _fark(s: dict[str, Any], o: dict[str, Any] | None, alan: str) -> str:
    if not isinstance(o, dict) or not isinstance(o.get(alan), int | float):
        return ""  # önceki koşu yok ya da kaydında bu sayı yok
    if s["olculemedi"] or o.get("olculemedi") != 0:
        return " (karşılaştırılamaz)"
    fark = s[alan] - o[alan]
    if alan == "mrr":
        return " (=)" if fark == 0 else f" ({fark:+.2f})"
    return " (=)" if fark == 0 else f" ({fark:+d})"


def ozet_tablosu(simdi: Sayilar, once: Sayilar | None) -> str:
    """Kip başına ilk 10, ilk 3 (x/(n−ö) ve Wilson %95 aralığı), MRR@10 ve ölçülemeyen; önceki
    koşu verilirse fark (iki koşudan birinde ölçülemeyen varsa "karşılaştırılamaz"). İsabet sorusu
    olmayan kip yazılmaz."""
    satirlar = ["| kip | ilk 10 | ilk 3 | MRR@10 | ölçülemedi |", "|---|---|---|---|---|"]
    for kip, s in simdi.items():
        if not s["n"]:  # bu kipte isabet sorusu yok (yalnız "yok" sorusu ya da hiç)
            continue
        o = (once or {}).get(kip)
        hucre = [_oran(s[a], s["n"], s["olculemedi"]) + _fark(s, o, a) for a in ("ilk10", "ilk3")]
        hucre += [f"{s['mrr']:.2f}{_fark(s, o, 'mrr')}", str(s["olculemedi"])]
        satirlar.append(f"| {kip} | " + " | ".join(hucre) + " |")
    return "\n".join(satirlar)


def esli_tablosu(simdi: dict[str, dict[str, list[int]]], once: dict[str, Any] | None) -> str:
    """Önceki koşuyla eşli karşılaştırma: kip başına yalnız öncekinde / yalnız şimdikinde isabet
    eden soru sayısı ve kesin McNemar p; önceki koşu yoksa boş."""
    if not once:
        return ""
    satirlar = ["| kip | ilk 10: yalnız önce / yalnız şimdi (p) | ilk 3 |", "|---|---|---|"]
    for kip, s in simdi.items():
        hucre = []
        for alan in ("ilk10", "ilk3"):
            cift = sinav.esli(s, once.get(kip), alan)
            hucre.append(f"{cift[0]} / {cift[1]} (p={mcnemar(*cift):.2f})" if cift else "-")
        satirlar.append(f"| {kip} | " + " | ".join(hucre) + " |")
    return "Eşli karşılaştırma (kesin McNemar):\n\n" + "\n".join(satirlar)


def katman_tablosu(sorular: list[sinav.Soru], olcumler: list[sinav.Olcum]) -> str:
    """Yıldız katmanı verilmiş sorularda katman × kip ilk 10 ve ilk 3; katman yoksa boş."""
    katmanlar = sorted({str(s["katman"]) for s in sorular if s["katman"] is not None})
    if not katmanlar:
        return ""
    satirlar = ["| katman | kip | ilk 10 | ilk 3 |", "|---|---|---|---|"]
    kipler_ = list(dict.fromkeys(o["kip"] for o in olcumler))
    for katman in katmanlar:
        nolar = {s["no"] for s in sorular if str(s["katman"]) == katman}
        alt = sinav.sayilar([o for o in olcumler if o["no"] in nolar], kipler_)
        for kip, s in alt.items():
            hucre = [_oran(s[a], s["n"], s["olculemedi"]) for a in ("ilk10", "ilk3")]
            satirlar.append(f"| {temiz(katman)} | {kip} | " + " | ".join(hucre) + " |")
    return "\n".join(satirlar)


def yok_satiri(simdi: Sayilar) -> str:
    """ "Hazır araç yok" soruları: kip başına ilk 3'te gösterilen aday (araç bugün "güvenle yok"
    diyemez; isabet paydasına girmez); yok sorusu yoksa boş."""
    yok = {k: s["yok"] for k, s in simdi.items() if s["yok"]["n"]}
    if not yok:
        return ""
    hucre = [f"{k} {y['gosterilen']}/{3 * (y['n'] - y['olculemedi'])}" for k, y in yok.items()]
    n = next(iter(yok.values()))["n"]
    return f"Yok soruları ({n}; isabet paydasına girmez), ilk 3'te gösterilen aday: " + " · ".join(
        hucre
    )


def soru_tablosu(sorular: list[sinav.Soru], olcumler: list[sinav.Olcum]) -> str:
    """Soru numarası, zorluk, katman ve kip başına kabul edilen ilk cevabın sırası (`-` yok, `?`
    ölçülemedi, `*` en iyi cevap ilk 3'te, `yok:k` yok sorusunda ilk 3'te gösterilen aday)."""
    var = {o["kip"] for o in olcumler}
    kipler_ = [k for k in sinav.KIPLER if k in var]
    hucre = {(o["no"], o["kip"]): _sira_hucresi(o) for o in olcumler}
    satirlar = [
        "| soru | zorluk | katman | " + " | ".join(kipler_) + " |",
        "|---|---|---|" + "---|" * len(kipler_),
    ]
    for s in sorular:
        degerler = [hucre.get((s["no"], k), "") for k in kipler_]
        ek = " | ".join(temiz(s[a]) if s[a] is not None else "" for a in ("zorluk", "katman"))
        satirlar.append(f"| {s['no']} | {ek} | " + " | ".join(degerler) + " |")
    return "\n".join(satirlar)


def _sira_hucresi(o: sinav.Olcum) -> str:
    if o["durum"] == "olculemedi":
        return "?"
    if o["yok"]:
        return f"yok:{o['gosterilen']}"
    return f"{o['sira']}{'*' if o['ilk3'] else ''}" if o["sira"] else "-"
