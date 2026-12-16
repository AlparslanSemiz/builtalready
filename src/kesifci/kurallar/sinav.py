"""Kalıcı sınavın saf kuralları (`once-var-mi --sinav`): sınav dosyasını sorulara çevirir, kip
başına ilk 10, ilk 3 ve MRR@10 sayar (isabet ve durum `olcum.degerlendir`; ölçülemeyen soru
paydaya girmez), "hazır araç yok" sorusunda ilk 3'te gösterilen adayı ayrı sayar, önceki koşuyla
karşılaştırılabilirliği (deney koşulları, ölçülemeyen) söyler. Tablolar `sinav_rapor`.
Varsayılan çıktı sorgu metni ve depo adı taşımaz: yalnız sayı ve soru numarası."""

from collections.abc import Iterable
from typing import Any

from omurga.kesif.kurallar import sinav_kosul
from omurga.kesif.kurallar.istatistik import mrr
from omurga.kesif.kurallar.olcum import DUSTU, degerlendir, eksik_kaynaklar, isabet
from omurga.kesif.kurallar.temel import temizle

Soru = dict[str, Any]  # no, kabul, zorluk, katman, yok, kisa, cumle
Olcum = dict[str, Any]  # no, kip, durum, ilk3, sira, yok, gosterilen, satir
TURLER = ("kisa", "cumle")
TABAN = ("cumle-ad", "cumle-sorgu")  # model açıkken: yalnız ad tahmini, yalnız model sorguları
KAHIN = "cumle-kahin"  # tavan: insan yazımı amaç (`amac`) çağıranın amacı yolundan (T6)
WEB = "cumle-web"  # tam ürün + web üreticisi (T7; `LONCA_SINAV_WEB=1` açar)
KIPLER = ("kisa-kapali", "kisa-acik", "cumle-kapali", "cumle-acik", *TABAN, KAHIN, WEB)
KOSUL = (
    "model",
    "onbellek",
    "modelsiz_ortam",
    "kol",
    "katalog",
    "taze",
    "ihtiyac",
    "dizin",
    "kanal",
)
KOSUL += ("deney", "oneri_aile")  # eşleşmeyen iki koşu karşılaştırılmaz
EK_ALANLAR = ("ihlal", "yakin", "not", "amac")  # isteğe bağlı (`sinav_kosul`)


def tur(kip: str) -> str:
    """Kipin sorgu türü (`kisa`, `cumle`)."""
    return kip.split("-", 1)[0]


def kipler(model: bool, kahin: bool = False, web: bool = False) -> list[str]:
    """Koşulacak kipler; model kapalıyken (`--modelsiz`) model açık kollar ve tabanlar düşer;
    kâhin kolu yalnız `amac` taşıyan soru varsa (`kahin`), web kolu yalnız istenirse (`web`)."""
    istenen = {KAHIN: kahin, WEB: web}
    return [k for k in KIPLER if (model or k.endswith("-kapali")) and istenen.get(k, True)]


def uygun(soru: Soru, kip: str) -> bool:
    """Soru bu kipte ölçülür mü: kipin metni var; kâhin kolunda soru `amac` taşıyor."""
    return bool(soru[tur(kip)]) and (kip != KAHIN or soru.get("amac") is not None)


def sorular(veri: dict[str, Any]) -> list[Soru]:
    """İki biçim: ihtiyaç başına tablo (`kisa`, `cumle`, `kabul`, isteğe bağlı `zorluk`, `katman`,
    `beklenen`; tablo adı serbest) ya da altın set biçimi (`[[sorgu]]` `metin`, `tur`, `kabul`;
    aynı kabullü ardışık kısa ve cümle tek soru). "Hazır araç yok" sorusu: `kabul = []` ve
    `beklenen = "yok"`. Biçim dışı ya da boş dosya `ValueError` (ileti metin taşımaz)."""
    if isinstance(veri.get("sorgu"), list) and all("tur" in s for s in veri["sorgu"]):
        sonuc = _altin_bicimi(veri["sorgu"])
    else:
        tablolar = [
            v for v in veri.values() if isinstance(v, list) and v and isinstance(v[0], dict)
        ]
        if len(tablolar) != 1:
            raise ValueError("sınav dosyasında tek bir soru tablosu olmalı")
        sonuc = [_dogrula(i, s) for i, s in enumerate(tablolar[0], 1)]
    if not sonuc:
        raise ValueError("sınav dosyasında soru yok")
    return sonuc


def _altin_bicimi(satirlar: list[dict[str, Any]]) -> list[Soru]:
    sorular_: list[Soru] = []
    for i, s in enumerate(satirlar, 1):
        if (tur_ := s.get("tur")) not in TURLER:
            raise ValueError(f"satır {i}: tur kisa ya da cumle değil")
        son = sorular_[-1] if sorular_ else None
        if not son or son["kabul"] != s.get("kabul") or tur_ in son:
            son = {a: s.get(a) for a in ("kabul", "zorluk", "katman", "beklenen", *EK_ALANLAR)}
            sorular_.append(son)
        son[str(tur_)] = s.get("metin")
        son |= {a: s[a] for a in EK_ALANLAR if s.get(a) is not None}  # iki satırdan birinde
    return [_dogrula(i, s) for i, s in enumerate(sorular_, 1)]


def _dogrula(no: int, soru: dict[str, Any]) -> Soru:
    kabul, yok = soru.get("kabul"), soru.get("beklenen") == "yok"
    metinler = {t: soru.get(t) for t in TURLER}
    if soru.get("beklenen") not in (None, "yok"):
        raise ValueError(f'soru {no}: beklenen yalnız "yok" olabilir')
    if not (isinstance(kabul, list) and all(isinstance(k, str) for k in kabul)):
        raise ValueError(f"soru {no}: kabul dize listesi değil")
    if bool(kabul) == yok:
        raise ValueError(f'soru {no}: kabul boş ancak ve ancak beklenen "yok"')
    if not any(metinler.values()) or not all(
        m is None or isinstance(m, str) for m in metinler.values()
    ):
        raise ValueError(f"soru {no}: kisa ya da cumle dizesi yok")
    for alan in ("zorluk", "katman"):
        if (deger := soru.get(alan)) is not None and not isinstance(deger, str | int):
            raise ValueError(f"soru {no}: {alan} dize ya da sayı değil")
    ek = {a: soru.get(a) for a in ("zorluk", "katman")} | sinav_kosul.alanlar(no, soru)
    return {"no": no, "kabul": kabul, **ek, "yok": yok, **metinler}


def model_acik(kip: str) -> bool:
    """Kip model yolunu açar mı (ürünün `-acik` kolları, tabanlar ve kâhin)."""
    return kip.endswith("-acik") or kip in (*TABAN, KAHIN, WEB)


def olcum(soru: Soru, kip: str, sonuc: dict[str, Any]) -> Olcum:
    """Bir sorunun bir kipteki sonucu: durum (geçti, kaçtı, ölçülemedi; yok sorusunda `yok`), ilk 3
    (en iyi cevap), kabul edilen ilk cevabın sırası, ilk 3'te gösterilen aday sayısı, modelin
    düşüp düşmediği ve ayrıntı satırı (metin ve ad taşır; yalnız `--ayrinti`). Ölçülebilirlik
    isabetten bağımsızdır: bir kaynak taranamadıysa ya da model açık kipte model düştüyse soru
    isabet etse de ölçülemez (oran, Wilson ve MRR aynı tam ölçülmüş soru kümesinde)."""
    metin, gosterilen = soru[tur(kip)], min(3, len(sonuc["adaylar"]))
    dustu = model_acik(kip) and str(sonuc.get("model") or "").startswith(DUSTU)
    eksik = dustu or bool(eksik_kaynaklar(sonuc))
    ortak = {"no": soru["no"], "kip": kip, "gosterilen": gosterilen, "model_dustu": dustu}
    ortak |= sinav_kosul.olcum_ekleri(soru, sonuc, eksik)
    if soru["yok"]:
        satir = [metin, f"yok: ilk 3'te {gosterilen} aday", "-", "-", "-", "-"]
        return ortak | {"durum": "olculemedi" if eksik else "yok", "ilk3": False, "sira": None,
                        "yok": True, "satir": satir}  # fmt: skip
    durum, ilk3, satir = degerlendir({"metin": metin, "kabul": soru["kabul"]}, sonuc)
    tutan = isabet(sonuc["adaylar"], soru["kabul"])
    if eksik:
        durum, ilk3, tutan = "olculemedi", False, None
    return ortak | {"durum": durum, "ilk3": ilk3, "sira": tutan[0] if tutan else None,
                    "yok": False, "satir": satir}  # fmt: skip


def sayilar(olcumler: Iterable[Olcum], kipler_: Iterable[str]) -> dict[str, dict]:
    """Kip başına: `n` (yok dışı soru), `olculemedi`, ilk 10, ilk 3 (ikisinin paydası `n` −
    `olculemedi`), `mrr` (MRR@10, aynı payda); `yok` soruları ayrı (`n`, ilk 3'te `gosterilen`,
    `olculemedi`), isabet paydasına girmez."""
    gruplar: dict[str, list[Olcum]] = {k: [] for k in kipler_}
    for o in olcumler:
        gruplar[o["kip"]].append(o)
    return {k: _kip_sayilari(g) for k, g in gruplar.items()}


def _kip_sayilari(grup: list[Olcum]) -> dict[str, Any]:
    asil, yok = [o for o in grup if not o["yok"]], [o for o in grup if o["yok"]]
    olculen = [o for o in asil if o["durum"] != "olculemedi"]
    return {
        "n": len(asil),
        "olculemedi": len(asil) - len(olculen),
        "ilk10": sum(o["durum"] == "gecti" for o in olculen),
        "ilk3": sum(bool(o["ilk3"]) for o in olculen),
        "mrr": round(mrr((o["sira"] for o in olculen), len(olculen)), 4),
        "yok": {
            "n": len(yok),
            "gosterilen": sum(o["gosterilen"] for o in yok if o["durum"] == "yok"),
            "olculemedi": sum(o["durum"] == "olculemedi" for o in yok),
        },
        "kosul": sinav_kosul.sayilar(grup),
    }


def isabetler(olcumler: Iterable[Olcum]) -> dict[str, dict[str, list[int]]]:
    """Kip başına ilk 10'da ve ilk 3'te isabet eden ve ölçülemeyen soru numaraları (eşli
    karşılaştırma için geçmişe yazılır; metin ve ad yok)."""
    sonuc: dict[str, dict[str, list[int]]] = {}
    for o in olcumler:
        k = sonuc.setdefault(o["kip"], {"ilk10": [], "ilk3": [], "olculemedi": []})
        for alan, var in (("ilk10", o["durum"] == "gecti"), ("ilk3", bool(o["ilk3"])),
                          ("olculemedi", o["durum"] == "olculemedi")):  # fmt: skip
            if var:
                k[alan].append(o["no"])
    return sonuc


def aile_kosulu(aile: dict[str, int]) -> dict[str, str]:
    """Önerinin ailesi koşula: Codex dışı aile kullanıldıysa (ör. "claude", "claude+codex") alan
    yazılır; yalnız Codex ya da öneri yoksa alan yok (bu koşudan önceki kayıtlar gibi: onlarla
    karşılaştırılır). Farklı aileyle koşulan sınavlar karşılaştırılmaz."""
    kullanilan = sorted(a for a, n in aile.items() if a and n)
    return {"oneri_aile": "+".join(kullanilan)} if set(kullanilan) - {"codex"} else {}


def aile_kirilimi(cevap: dict[str, Any]) -> str:
    """Model cevabı satırının aile kırılımı (" · aile: claude 2, codex 18"); yoksa boş."""
    aile = cevap.get("aile") or {}
    return " · aile: " + ", ".join(f"{a} {n}" for a, n in sorted(aile.items())) if aile else ""


def karsilastirma(kayit: dict[str, Any], onceki: dict[str, Any] | None) -> tuple[dict | None, str]:
    """Önceki koşunun karşılaştırılabilir kayıt parçası ({"sayilar", "isabet"}) ve not. Deney
    koşulları (`KOSUL`) eşleşmiyorsa hiç karşılaştırılmaz; model durumu (kaç cümlede kullanıldı,
    kaçında düştü) farklıysa model açık kollar ve tabanlar düşer."""
    if not onceki:
        return None, "Fark: bu sınavın önceki koşusu yok"
    tarih, commit = (temizle(onceki.get(a, "?"))[:40] for a in ("tarih", "commit"))
    simdi, once_kosul = kayit["kosullar"], onceki.get("kosullar")
    once_kosul = once_kosul if isinstance(once_kosul, dict) else {}
    if farkli := [a for a in KOSUL if once_kosul.get(a) != simdi.get(a)]:
        return None, (f"Fark: önceki koşu ({tarih}, commit {commit}) başka deney koşullarında "
                      f"({', '.join(farkli)}): karşılaştırılamaz")  # fmt: skip
    parca = {
        a: dict(onceki[a]) if isinstance(onceki.get(a), dict) else {} for a in ("sayilar", "isabet")
    }
    notu = f"Fark: önceki koşuya göre ({tarih}, commit {commit})"
    if onceki.get("model") != kayit["model"]:
        for kip in [k for k in KIPLER if model_acik(k)]:
            for bolum in parca.values():
                bolum.pop(kip, None)
        notu += "; model durumu farklı, model açık kollar karşılaştırılamaz"
    return parca, notu


def esli(simdi: dict[str, list[int]], once: object, alan: str) -> tuple[int, int] | None:
    """Aynı sorularda eşli karşılaştırma: (yalnız öncekinde, yalnız şimdikinde isabet eden soru
    sayısı); iki koşudan birinde ölçülemeyen soru ya da eksik kayıt varsa None."""
    if not isinstance(once, dict) or not all(
        isinstance(once.get(a), list) for a in (alan, "olculemedi")
    ):
        return None
    if once["olculemedi"] or simdi["olculemedi"]:
        return None
    a, b = set(once[alan]), set(simdi[alan])
    return len(a - b), len(b - a)
