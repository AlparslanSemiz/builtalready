"""İhtiyacın koşulları (saf; deney T10): dışlanan terimin aramadan ayıklanması (P1: "Node.js
olmasın", "without Docker" aramaya girip dışlananı yukarı taşımasın) ve dil kapısı (P2: Türkçe ya
da olumsuz koşullu kısa sorgu da modele gider). Sözcük listeleri genel Türkçe ve İngilizce işlev
sözcükleridir; hiçbir aracın ya da sınav sorusunun adı yazılmaz."""

import re
from collections.abc import Iterable

OLUMSUZ = frozenset(
    {"without", "no", "not", "except", "excluding", "non", "avoid", "olmasın", "olmasin",
     "olmadan", "kullanmadan", "gerektirmeyen", "istemeden", "hariç", "haric", "değil", "degil"}
)  # fmt: skip
TR_SOZ = frozenset(
    {"ve", "ile", "için", "icin", "bir", "bu", "şu", "olan", "gibi", "veya", "ya", "da", "de",
     "mi", "lazım", "lazim", "istiyorum", "arıyorum", "ariyorum", "yapan", "eden", "araç", "arac",
     "aracı", "araci", "kütüphane", "kutuphane", "bana", "nasıl", "nasil", "hangi", "her", "tüm",
     "tum", "çok", "cok", "olmalı", "olmali", "yerel", "dosya", "otomatik", "kendi"}
)  # fmt: skip
TR_EK = ("lari", "leri", "ları", "masın", "mesin", "madan", "meden", "iyor", "uyor", "abilen",
         "ebilen", "yacak", "yecek", "sını", "sini", "ında", "inde")  # fmt: skip
SIZ = ("sız", "siz", "suz", "süz")  # "bağımlılıksız": olumsuz koşul eki
SOZ = re.compile(r"[\w.+#'’-]+")


def _kok(soz: str) -> str:
    """Kesme işaretli ekten (Docker'sız) ve sondaki noktalamadan arınmış küçük harfli sözcük."""
    return re.split(r"['’]", soz.casefold(), maxsplit=1)[0].strip(".-")


def turkce_mi(metin: str) -> bool:
    """ASCII dışı harf, Türkçe işlev sözcüğü ya da (6+ harfli sözcükte) Türkçe ek taşıyor mu."""
    if any(h.isalpha() and not h.isascii() for h in metin):
        return True
    sozler = [_kok(s) for s in SOZ.findall(metin)]
    return any(s in TR_SOZ or (len(s) >= 6 and s.endswith(TR_EK)) for s in sozler)


def kosullu_mu(metin: str) -> bool:
    """Olumsuz koşul işareti (without, no, olmasın, -sız eki, "x-free") taşıyor mu."""
    for ham in SOZ.findall(metin):
        s, ek = _kok(ham), ham.casefold()
        if s in OLUMSUZ or s.endswith("-free") or (len(ek) >= 6 and ek.endswith(SIZ)):
            return True
    return False


def dislanan_sozler(dislananlar: Iterable[str]) -> set[str]:
    """Dışlanan öğelerin sözcükleri, noktalı adların parçaları ve bitişik biçimi (node.js →
    node.js, node, js, nodejs)."""
    sozler: set[str] = set()
    for oge in dislananlar:
        for ham in SOZ.findall(oge):
            s = _kok(ham)
            parca = [p for p in re.split(r"[.+#-]", s) if len(p) >= 2]
            sozler |= {s, "".join(parca), *parca}
    return sozler - {""}


def dislamasiz(metin: str, dislananlar: Iterable[str]) -> str:
    """Metinden dışlanan sözcükler ve olumsuz koşul işaretleri çıkar (aramaya girmesinler)."""
    yasak = dislanan_sozler(dislananlar)
    if not yasak:
        return metin
    kalan = [s for s in SOZ.findall(metin) if _kok(s) not in yasak | OLUMSUZ]
    return " ".join(kalan)


def temiz_sorgular(sorgular: Iterable[str], dislananlar: Iterable[str]) -> list[str]:
    """Model sorgularından dışlanan sözcükler çıkar; boşalan ve tekrar eden sorgu düşer."""
    dislananlar = list(dislananlar)
    temiz = (" ".join(dislamasiz(q, dislananlar).split()) for q in sorgular)
    return list(dict.fromkeys(q for q in temiz if q))
