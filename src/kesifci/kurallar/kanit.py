"""Hakem kanıtının saf denetimi (tur 10; `kurallar/hakem.dogrulanan`): hakemin alıntısı yalnız
adayın açıklaması ve README'sinde, sözcük sınırında aranır (CJK metinde alt dizi, en az
`CJK_EN_AZ` harf). Alıntı en az iki sözcük, ayrıca `SOZ_EN_AZ` sözcük ya da `HARF_EN_AZ` harf
olmalı; yalnız aracın adı (README başlığı) kanıt değil; üç noktayla kısaltılmışsa her parça en az
`PARCA_EN_AZ` sözcük ve metindeki sırayla geçmeli. Olumsuzluk içermeyen alıntının hemen önündeki
`OLUMSUZ_PENCERE` sözcükte olumsuzluk varsa o geçiş kanıt sayılmaz ("No Docker required" içinde
"Docker required" ihlal kanıtı değildir). Alıntının yönü koşul türüne ve hakemin durumuna göre
`YON` tablosundan. Dil koşulu alıntıyla değil, GitHub'ın `language` alanıyla belirlenir (yalnız
karşılandı kanıtı)."""

import re
from typing import NamedTuple

SOZ_EN_AZ, HARF_EN_AZ, PARCA_EN_AZ, OLUMSUZ_PENCERE = 3, 15, 2, 3
ANLAMLI_EN_AZ, CJK_EN_AZ = 4, 6
OLUMSUZ = frozenset({"no", "not", "without", "never", "none", "neither", "nor", "değil", "yok",
                     "olmadan", "gerektirmez", "desteklemez", "içermez"})  # fmt: skip
DUZELTME = ((r"n['’]t\b", " not"), (r"\bnot only\b", "only"), (r"(?<=\w)-free\b", " without"),
            (r"\bfree of\b", "without"))  # fmt: skip  # "no longer" "no"yu taşır
DOLGU = frozenset({"with", "that", "from", "this", "into", "have", "does", "your", "their",
                   "they", "them", "than", "will", "also", "only", "some", "such", "which",
                   "when", "what", "requires", "required", "require", "requiring", "needs", "need",
                   "uses", "using", "built", "based", "running", "runs"})  # fmt: skip
# anlamlı sayılmayan ≥ 4 harfli sözcükler; koşulun yüklemi de ("requires Docker"da yalnız Docker)
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")
AYRAC = "\x00"  # açıklama ile README arasında: alıntı ikisini birden kapsayamaz
UC_NOKTA = re.compile(r"\.\.\.|…")


class Yon(NamedTuple):
    """Hakemin durumunun alıntıdan istediği: olumsuzluk (True içerir, False içermez, None fark
    etmez), koşulun anlamlı sözcüğü (≥ `ANLAMLI_EN_AZ` harf, kök toleranslı) ve ihlalse eler mi."""

    olumsuz: bool | None
    sozcuk: bool = False
    eler: bool = True


YON = {  # (koşul türü, hakemin durumu) → kural; tabloda olmayan durum kanıt değildir
    ("is", "met"): Yon(olumsuz=False),
    ("must", "met"): Yon(olumsuz=False),
    ("must", "violated"): Yon(olumsuz=True, sozcuk=True),
    ("must_not", "violated"): Yon(olumsuz=False, sozcuk=True),
    ("must_not", "met"): Yon(olumsuz=True),
    ("is", "violated"): Yon(olumsuz=None, eler=False),  # başka tür araç: geriletir, elemez
}


def eler(tur: str) -> bool:
    """Bu türün kanıtlı ihlali (kaynağı "girdi"yse) adayı eler mi (`YON`)."""
    return YON[tur, "violated"].eler


def sozcukler(metin: str) -> list[str]:
    """Küçük harfli sözcükler; "n't" "not", "-free" ve "free of" "without" olur (olumsuzluk sözcük
    olarak görünsün), "not only" olumsuzluk değildir."""
    metin = metin.casefold()
    for kalip, yerine in DUZELTME:
        metin = re.sub(kalip, yerine, metin)
    return re.findall(r"[^\W_]+", metin)


def metin(aciklama: str, readme: str) -> list[str]:
    """Kanıt aranan sözcük dizisi: yalnız açıklama ve README (ad, konu, dil değil)."""
    return [*sozcukler(aciklama), AYRAC, *sozcukler(readme)]


def _olumsuz(dizi: list[str], i: int) -> bool:
    return bool(OLUMSUZ & set(dizi[max(0, i - OLUMSUZ_PENCERE) : i]))


def _bul(parca: list[str], dizi: list[str], bas: int, pencere: bool) -> int | None:
    """`bas`tan sonra parçanın (`pencere`: olumsuzlanmamış) ilk geçişinin bittiği yer ya da None."""
    n = len(parca)
    for i in range(bas, len(dizi) - n + 1):
        if dizi[i : i + n] == parca and not (pencere and _olumsuz(dizi, i)):
            return i + n
    return None


def gecerli(alinti: str, dizi: list[str], ad: str = "") -> bool:
    """Alıntı kanıt mı (modül belgesi; `ad` adayın adı)."""
    if CJK.search(alinti):
        bitisik = "".join(sozcukler(alinti))
        return len(bitisik) >= CJK_EN_AZ and bitisik in "".join(dizi)
    parcalar = [p for p in (sozcukler(p) for p in UC_NOKTA.split(alinti)) if p]
    tumu = [s for p in parcalar for s in p]
    if len(tumu) < 2 or (len(tumu) < SOZ_EN_AZ and len("".join(tumu)) < HARF_EN_AZ):
        return False
    if set(tumu) <= set(sozcukler(ad)) or (
        len(parcalar) > 1 and any(len(p) < PARCA_EN_AZ for p in parcalar)
    ):
        return False
    konum, pencere = 0, not OLUMSUZ & set(tumu)
    for parca in parcalar:
        if (son := _bul(parca, dizi, konum, pencere)) is None:
            return False
        konum = son
    return True


def _ayni_kok(a: str, b: str) -> bool:
    """Ortak önek en az `ANLAMLI_EN_AZ` ve kısa sözcüğün iki harf eksiği (çoğul, çekim ekleri)."""
    n = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return n >= max(ANLAMLI_EN_AZ, min(len(a), len(b)) - 2)


def _kosul_sozcugu(kosul_metni: str, alinti: str) -> bool:
    sozler = sozcukler(alinti)
    bitisik = "".join(sozler) if CJK.search(alinti) else ""
    return any(
        s in bitisik or any(_ayni_kok(s, a) for a in sozler)
        for s in sozcukler(kosul_metni)
        if len(s) >= ANLAMLI_EN_AZ and s not in DOLGU
    )


def yonlu(kosul: dict[str, str], denetim: dict[str, str], dizi: list[str], ad: str) -> bool:
    """Hakemin met/violated'ı kanıt mı: alıntı geçerli (`gecerli`) ve yönü `YON`'a uyuyor."""
    yon = YON.get((kosul["tur"], denetim["s"]))
    if yon is None or not gecerli(denetim["q"], dizi, ad):
        return False
    if yon.olumsuz is not None and bool(OLUMSUZ & set(sozcukler(denetim["q"]))) != yon.olumsuz:
        return False
    return not yon.sozcuk or _kosul_sozcugu(kosul["metin"], denetim["q"])


DIL_AILESI = ({"go", "golang"}, {"javascript", "typescript", "node.js", "nodejs", "node"},
              {"python", "jupyter notebook"}, {"shell", "bash"})  # fmt: skip


def _dil(ad: str) -> object:
    """Dilin karşılaştırma biçimi: takma adların ailesi (`DIL_AILESI`) ya da kendisi."""
    ad = ad.strip().casefold()
    return next((i for i, aile in enumerate(DIL_AILESI) if ad in aile), ad)


def dil_durumu(istenen: str, dil: object) -> str:
    """Dil koşulu GitHub'ın `language` alanından: yalnız "met" kanıtı olabilir (aynı dil ya da
    takma adı); başka ya da bilinmeyen dil "unknown" (Rust'la yazılmış Python aracı elenmez)."""
    return "met" if _dil(str(dil or "")) == _dil(istenen) else "unknown"
