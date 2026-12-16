"""Hakem kanıtının saf denetimi (tur 10; `kurallar/hakem.dogrulanan`): hakemin alıntısı yalnız
adayın açıklaması ve README'sinde, sözcük sınırında aranır. Alıntı en az `SOZ_EN_AZ` sözcük ya da
`HARF_EN_AZ` harf olmalı; üç noktayla kısaltılmışsa her parça en az `PARCA_EN_AZ` sözcük ve
metindeki sırayla geçmeli. Alıntının hemen önündeki `OLUMSUZ_PENCERE` sözcükte olumsuzluk varsa
(alıntı onu içermiyorsa) o geçiş kanıt sayılmaz ("No Docker required" içinde "Docker required"
ihlal kanıtı değildir). Dil koşulu alıntıyla değil, GitHub'ın `language` alanıyla belirlenir
(yalnız karşılandı kanıtı)."""

import re

SOZ_EN_AZ, HARF_EN_AZ, PARCA_EN_AZ, OLUMSUZ_PENCERE = 3, 15, 2, 3
OLUMSUZ = frozenset({"no", "not", "without", "never"})
AYRAC = "\x00"  # açıklama ile README arasında: alıntı ikisini birden kapsayamaz
UC_NOKTA = re.compile(r"\.\.\.|…")


def sozcukler(metin: str) -> list[str]:
    """Küçük harfli sözcükler; "n't" kısaltması "not" olur (olumsuzluk sözcük olarak görünsün)."""
    return re.findall(r"[^\W_]+", re.sub(r"n['’]t\b", " not", metin.casefold()))


def metin(aciklama: str, readme: str) -> list[str]:
    """Kanıt aranan sözcük dizisi: yalnız açıklama ve README (ad, konu, dil değil)."""
    return [*sozcukler(aciklama), AYRAC, *sozcukler(readme)]


def _olumsuz(dizi: list[str], i: int) -> bool:
    return bool(OLUMSUZ & set(dizi[max(0, i - OLUMSUZ_PENCERE) : i]))


def _bul(parca: list[str], dizi: list[str], bas: int) -> int | None:
    """`bas`tan sonra parçanın olumsuzlanmamış ilk geçişinin bittiği yer; yoksa None."""
    n = len(parca)
    for i in range(bas, len(dizi) - n + 1):
        if dizi[i : i + n] == parca and not _olumsuz(dizi, i):
            return i + n
    return None


def gecerli(alinti: str, dizi: list[str]) -> bool:
    """Alıntı kanıt mı (modül belgesi)."""
    parcalar = [p for p in (sozcukler(p) for p in UC_NOKTA.split(alinti)) if p]
    tumu = [s for p in parcalar for s in p]
    if not tumu or (len(tumu) < SOZ_EN_AZ and len("".join(tumu)) < HARF_EN_AZ):
        return False
    if len(parcalar) > 1 and any(len(p) < PARCA_EN_AZ for p in parcalar):
        return False
    konum = 0
    for parca in parcalar:
        if (son := _bul(parca, dizi, konum)) is None:
            return False
        konum = son
    return True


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
