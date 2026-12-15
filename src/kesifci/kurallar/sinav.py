"""Kalıcı sınavın saf kuralları (`once-var-mi --sinav`): sınav dosyasını sorulara çevirir, kip
başına ilk 10 ve ilk 3 sayar (isabet ve durum `olcum.degerlendir`), önceki koşuyla farkı yazar.
Varsayılan çıktı sorgu metni ve depo adı taşımaz: yalnız sayı ve soru numarası."""

from collections.abc import Iterable
from typing import Any

from omurga.kesif.kurallar.olcum import degerlendir, isabet

Soru = dict[str, Any]  # no, kabul, zorluk, kisa, cumle
Olcum = dict[str, Any]  # no, kip, durum, ilk3, sira, satir
TURLER = ("kisa", "cumle")
KIPLER = tuple((tur, model) for tur in TURLER for model in (False, True))
DEPO = r"^[\w.-]+/[\w.-]+$"


def kip_adi(tur: str, model: bool) -> str:
    """Geçmiş kaydındaki ve tablodaki kip anahtarı: `kisa-kapali`, `cumle-acik`…"""
    return f"{tur}-{'acik' if model else 'kapali'}"


def sorular(veri: dict[str, Any]) -> list[Soru]:
    """İki biçim: ihtiyaç başına tablo (`kisa`, `cumle`, `kabul`, isteğe bağlı `zorluk`; tablo adı
    serbest) ya da altın set biçimi (`[[sorgu]]` `metin`, `tur`, `kabul`; aynı kabullü ardışık
    kısa ve cümle tek soru). Biçim dışı dosya `ValueError` (ileti metin taşımaz)."""
    if isinstance(veri.get("sorgu"), list) and all("tur" in s for s in veri["sorgu"]):
        return _altin_bicimi(veri["sorgu"])
    tablolar = [v for v in veri.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
    if len(tablolar) != 1:
        raise ValueError("sınav dosyasında tek bir soru tablosu olmalı")
    return [_dogrula(i, s) for i, s in enumerate(tablolar[0], 1)]


def _altin_bicimi(satirlar: list[dict[str, Any]]) -> list[Soru]:
    sorular_: list[Soru] = []
    for i, s in enumerate(satirlar, 1):
        if (tur := s.get("tur")) not in TURLER:
            raise ValueError(f"satır {i}: tur kisa ya da cumle değil")
        son = sorular_[-1] if sorular_ else None
        if not son or son["kabul"] != s.get("kabul") or tur in son:
            son = {"kabul": s.get("kabul"), "zorluk": s.get("zorluk")}
            sorular_.append(son)
        son[str(tur)] = s.get("metin")
    return [_dogrula(i, s) for i, s in enumerate(sorular_, 1)]


def _dogrula(no: int, soru: dict[str, Any]) -> Soru:
    kabul, zorluk = soru.get("kabul"), soru.get("zorluk")
    metinler = {t: soru.get(t) for t in TURLER}
    if not (isinstance(kabul, list) and kabul and all(isinstance(k, str) for k in kabul)):
        raise ValueError(f"soru {no}: kabul boş ya da dize listesi değil")
    if not any(metinler.values()) or not all(
        m is None or isinstance(m, str) for m in metinler.values()
    ):
        raise ValueError(f"soru {no}: kisa ya da cumle dizesi yok")
    if zorluk is not None and not isinstance(zorluk, str | int):
        raise ValueError(f"soru {no}: zorluk dize ya da sayı değil")
    return {"no": no, "kabul": kabul, "zorluk": zorluk, **metinler}


def olcum(soru: Soru, tur: str, model: bool, sonuc: dict[str, Any]) -> Olcum:
    """Bir sorunun bir kipteki sonucu: durum (geçti, kaçtı, ölçülemedi), ilk 3 (en iyi cevap),
    kabul edilen ilk cevabın sırası ve ayrıntı satırı (metin ve ad taşır; yalnız `--ayrinti`)."""
    durum, ilk3, satir = degerlendir({"metin": soru[tur], "kabul": soru["kabul"]}, sonuc)
    tutan = isabet(sonuc["adaylar"], soru["kabul"])
    return {
        "no": soru["no"],
        "kip": kip_adi(tur, model),
        "durum": durum,
        "ilk3": ilk3,
        "sira": tutan[0] if tutan else None,
        "satir": satir,
    }


def kipler(model: bool) -> list[tuple[str, bool]]:
    """Koşulacak kipler; model kapalıyken (`--modelsiz`) model açık kollar düşer."""
    return [k for k in KIPLER if model or not k[1]]


def sayilar(olcumler: Iterable[Olcum], kipler_: Iterable[tuple[str, bool]]) -> dict[str, dict]:
    """Kip başına soru sayısı, ilk 10, ilk 3 ve ölçülemeyen."""
    sonuc = {kip_adi(*k): {"n": 0, "ilk10": 0, "ilk3": 0, "olculemedi": 0} for k in kipler_}
    for o in olcumler:
        s = sonuc[o["kip"]]
        s["n"] += 1
        s["ilk10"] += o["durum"] == "gecti"
        s["ilk3"] += bool(o["ilk3"])
        s["olculemedi"] += o["durum"] == "olculemedi"
    return sonuc


def _fark(simdi: int, once: object) -> str:
    if not isinstance(once, int):  # önceki koşu yok ya da kaydında bu sayı yok
        return ""
    return " (=)" if simdi == once else f" ({simdi - once:+d})"


def ozet_tablosu(simdi: dict[str, dict[str, int]], once: dict[str, dict[str, int]] | None) -> str:
    """Kip başına satır; önceki koşu verilirse her sayının yanında farkı."""
    satirlar = ["| kip | ilk 10 | ilk 3 | ölçülemedi |", "|---|---|---|---|"]
    for kip, s in simdi.items():
        o = (once or {}).get(kip)
        o = o if isinstance(o, dict) else {}
        hucreler = [f"{s[a]}/{s['n']}{_fark(s[a], o.get(a))}" for a in ("ilk10", "ilk3")]
        hucreler.append(f"{s['olculemedi']}{_fark(s['olculemedi'], o.get('olculemedi'))}")
        satirlar.append(f"| {kip} | " + " | ".join(hucreler) + " |")
    return "\n".join(satirlar)


def karsilastirma(kayit: dict[str, Any], onceki: dict[str, Any] | None) -> tuple[dict | None, str]:
    """Önceki koşunun karşılaştırılabilir sayıları ve not. Model durumu (açık mı, kaç cümlede
    kullanıldı, kaçında düştü) farklıysa model açık kolların farkı yazılmaz."""
    if not onceki:
        return None, "Fark: bu sınavın önceki koşusu yok"
    once = onceki.get("sayilar")
    once = dict(once) if isinstance(once, dict) else {}
    tarih, commit = (str(onceki.get(a, "?"))[:40] for a in ("tarih", "commit"))
    notu = f"Fark: önceki koşuya göre ({tarih}, commit {commit})"
    if onceki.get("model") != kayit["model"]:
        for tur in TURLER:
            once.pop(kip_adi(tur, True), None)
        notu += "; model durumu farklı, model açık kollar karşılaştırılamaz"
    return once, notu


def soru_tablosu(sorular_: list[Soru], olcumler: list[Olcum]) -> str:
    """Soru numarası, zorluk ve kip başına kabul edilen ilk cevabın sırası (`-` yok, `?` ölçülemedi,
    `*` en iyi cevap ilk 3'te); metin ve ad yok."""
    var = {o["kip"] for o in olcumler}
    kipler_ = [kip_adi(*k) for k in KIPLER if kip_adi(*k) in var]
    hucre = {(o["no"], o["kip"]): _sira_hucresi(o) for o in olcumler}
    satirlar = [
        "| soru | zorluk | " + " | ".join(kipler_) + " |",
        "|---|---|" + "---|" * len(kipler_),
    ]
    for s in sorular_:
        degerler = [hucre.get((s["no"], k), "") for k in kipler_]
        satirlar.append(f"| {s['no']} | {s['zorluk'] or ''} | " + " | ".join(degerler) + " |")
    return "\n".join(satirlar)


def _sira_hucresi(o: Olcum) -> str:
    if o["durum"] == "olculemedi":
        return "?"
    return f"{o['sira']}{'*' if o['ilk3'] else ''}" if o["sira"] else "-"
