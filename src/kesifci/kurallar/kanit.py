"""Hakem kanıtının saf denetimi (tur 10; `kurallar/hakem.dogrulanan`): hakemin alıntısı yalnız
adayın açıklaması ve README'sinde, sözcük sınırında aranır (CJK metinde alt dizi, en az
`CJK_EN_AZ` harf). Alıntı en az iki sözcük olmalı; koşulun sözcüğünü taşımıyorsa ayrıca `SOZ_EN_AZ`
sözcük ya da `HARF_EN_AZ` harf. Yalnız aracın adı (README başlığı) kanıt değil; üç noktayla
kısaltılmışsa her parça en az `PARCA_EN_AZ` sözcük ve metindeki sırayla geçmeli. Olumsuzluk
içermeyen alıntının hemen önündeki `OLUMSUZ_PENCERE` sözcükte olumsuzluk varsa o geçiş kanıt
sayılmaz ("No Docker required" içinde "Docker required"). Alıntının yönü koşulun SÖZCÜĞÜNE göredir
(`anis`): "cookie-free web analytics" analitiği doğrular, çerezi olumsuzlar. Dil koşulu alıntıyla
değil GitHub'ın `language` alanıyla (yalnız karşılandı kanıtı), lisans koşulu GitHub lisansıyla
(`lisans_durumu`) belirlenir."""

import re
from collections.abc import Sequence
from typing import NamedTuple

SOZ_EN_AZ, HARF_EN_AZ, PARCA_EN_AZ, OLUMSUZ_PENCERE = 3, 15, 2, 3
ANLAMLI_EN_AZ, CJK_EN_AZ = 4, 6
OLUMSUZ = frozenset({"no", "not", "without", "never", "none", "neither", "nor", "değil", "yok",
                     "olmadan", "gerektirmez", "desteklemez", "içermez"})  # fmt: skip
DUZELTME = ((r"n['’]t\b", " not"), (r"\bnot only\b", "only"),
            (r"\bfree of\b", "without"))  # fmt: skip  # "no longer" "no"yu taşır
YUKLEM_OLUMSUZ = frozenset({"not", "never", "değil", "yok", "olmadan", "gerektirmez",
                            "desteklemez", "içermez"})  # fmt: skip  # sözcüğün ARDINDAN gelen
ARDIL_OLUMSUZ = frozenset(
    {"free", "less"}
)  # "cookie-free", "cookie free": önceki sözcüğü olumsuzlar
DOLGU = frozenset({"with", "that", "from", "this", "into", "have", "does", "your", "their",
                   "they", "them", "than", "will", "also", "only", "some", "such", "which",
                   "when", "what", "requires", "required", "require", "requiring", "needs", "need",
                   "uses", "using", "built", "based", "running", "runs"})  # fmt: skip
# anlamlı sayılmayan ≥ 4 harfli sözcükler; koşulun yüklemi de ("requires Docker"da yalnız Docker)
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")
CUMLECIK = re.compile(r"[,;:!?()\n—–]|\.(?=\s|$)|\s-\s")  # olumsuzluğun aşamadığı sınır
AYRAC = "\x00"  # açıklama ile README arasında: alıntı ikisini birden kapsayamaz
UC_NOKTA = re.compile(r"\.\.\.|…")


def eler(tur: str) -> bool:
    """Bu türün kanıtlı ihlali (kaynağı "girdi"yse) adayı eler mi: iş koşulu elemez, geriletir."""
    return tur != "is"


def sozcukler(metin: str) -> list[str]:
    """Küçük harfli sözcükler; "n't" "not", "free of" "without" olur (olumsuzluk sözcük olarak
    görünsün), "not only" olumsuzluk değildir."""
    metin = metin.casefold()
    for kalip, yerine in DUZELTME:
        metin = re.sub(kalip, yerine, metin)
    return re.findall(r"[^\W_]+", metin)


class Dizi(NamedTuple):
    """Metnin sözcükleri ve her sözcüğün cümleciğinin başladığı yer: olumsuzluk virgülü ya da
    noktayı aşmaz ("no cookies, self-hosted" barındırmayı olumsuzlamaz)."""

    sozler: list[str]
    bas: list[int]


def dizi(metin: str) -> Dizi:
    """Metin → sözcük dizisi (`CUMLECIK` sınırlarıyla)."""
    sozler: list[str] = []
    bas: list[int] = []
    for parca in CUMLECIK.split(metin):
        yeni = sozcukler(parca)
        bas += [len(sozler)] * len(yeni)
        sozler += yeni
    return Dizi(sozler, bas)


def metin(*parcalar: str) -> Dizi:
    """Kanıt aranan dizi: yalnız açıklama, README ve ek kanıt (ad, konu, dil değil), aralarında
    `AYRAC` (alıntı iki parçaya yayılamaz)."""
    sonuc = Dizi([], [])
    for p in parcalar:
        n, d = len(sonuc.sozler), dizi(p)
        sonuc.sozler.extend([*d.sozler, AYRAC])
        sonuc.bas.extend([*(b + n for b in d.bas), n + len(d.sozler)])
    return sonuc


def _olumsuz(d: Dizi, i: int) -> bool:
    return bool(OLUMSUZ & set(d.sozler[max(d.bas[i], i - OLUMSUZ_PENCERE) : i]))


def _bul(parca: list[str], d: Dizi, bas: int, pencere: bool) -> int | None:
    """`bas`tan sonra parçanın (`pencere`: olumsuzlanmamış) ilk geçişinin bittiği yer ya da None."""
    n = len(parca)
    for i in range(bas, len(d.sozler) - n + 1):
        if d.sozler[i : i + n] == parca and not (pencere and _olumsuz(d, i)):
            return i + n
    return None


def gecerli(alinti: str, d: Dizi, ad: str = "", kosullu: bool = False) -> bool:
    """Alıntı kanıt mı (modül belgesi; `ad` adayın adı, `kosullu`: koşulun sözcüğünü taşıyor)."""
    if CJK.search(alinti):
        bitisik = "".join(sozcukler(alinti))
        return len(bitisik) >= CJK_EN_AZ and bitisik in "".join(d.sozler)
    parcalar = [p for p in (sozcukler(p) for p in UC_NOKTA.split(alinti)) if p]
    tumu = [s for p in parcalar for s in p]
    kisa = len(tumu) < SOZ_EN_AZ and len("".join(tumu)) < HARF_EN_AZ
    if len(tumu) < 2 or (kisa and not kosullu):
        return False
    if set(tumu) <= set(sozcukler(ad)) or (
        len(parcalar) > 1 and any(len(p) < PARCA_EN_AZ for p in parcalar)
    ):
        return False
    konum, pencere = 0, not OLUMSUZ & set(tumu)
    for parca in parcalar:
        if (son := _bul(parca, d, konum, pencere)) is None:
            return False
        konum = son
    return True


def konu_karsilar(kosul_metni: str, konular: Sequence[str]) -> bool:
    """Zorunlu koşulun bütün anlamlı sözcükleri GitHub konularında mı ("runs on Linux" → linux):
    konuyu deponun sahibi yazar, README'si kısa araç için kanıttır. İş koşulunda kullanılmaz."""
    sozler = [s for s in sozcukler(kosul_metni) if len(s) >= ANLAMLI_EN_AZ and s not in DOLGU]
    konu = {s for k in konular for s in sozcukler(k)}
    return bool(sozler) and all(any(_ayni_kok(s, k) for k in konu) for s in sozler)


def is_konusu(is_metni: str, konular: Sequence[str]) -> bool:
    """İşin bütün anlamlı sözcükleri (en az iki) TEK bir GitHub konusunda mı: "static site
    generation" → `static-site-generator`. Ayrı konulara dağılmış sözcükler iş kanıtı değildir."""
    sozler = _anlamli(is_metni)
    return len(sozler) >= 2 and any(
        all(any(_ayni_kok(s, k) for k in sozcukler(konu)) for s in sozler) for konu in konular
    )


def _ayni_kok(a: str, b: str) -> bool:
    """Ortak önek en az `ANLAMLI_EN_AZ` ve kısa sözcüğün iki harf eksiği (çoğul, çekim ekleri)."""
    n = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return n >= max(ANLAMLI_EN_AZ, min(len(a), len(b)) - 2)


def _govde(soz: str) -> str:
    """ "cookieless" → "cookie": olumsuz ekin gövdesi (kısa sözcükte ek sayılmaz)."""
    return soz[:-4] if soz.endswith("less") and len(soz) >= ANLAMLI_EN_AZ + 4 else soz


def _olumsuz_mu(d: Dizi, i: int) -> bool:
    """Sözcük kendi cümleciğinde olumsuzlanmış mı: önündeki pencerede olumsuzluk ("no tracking
    cookies"), hemen ardında "free"/"less" ("cookie-free"), iki sözcük içinde yüklem olumsuzluğu
    ("Docker is not required", "Docker kurulumu gerektirmez") ya da "-less" eki."""
    ard = [s for s, b in zip(d.sozler[i + 1 : i + 3], d.bas[i + 1 : i + 3], strict=True)
           if b == d.bas[i]]  # fmt: skip
    ek = _govde(d.sozler[i]) != d.sozler[i] or bool(ARDIL_OLUMSUZ & set(ard[:1]))
    return ek or _olumsuz(d, i) or bool(YUKLEM_OLUMSUZ & set(ard))


def _anlamli(kosul_metni: str) -> list[str]:
    """Koşulun anlam taşıyan sözcükleri (gövdeleriyle)."""
    return [_govde(s) for s in sozcukler(kosul_metni)
            if len(s) >= ANLAMLI_EN_AZ and s not in DOLGU | OLUMSUZ | ARDIL_OLUMSUZ]  # fmt: skip


def olumlu_kosul(kosul_metni: str) -> bool:
    """Koşul bir şeyin varlığını mı istiyor ("cookieless tracking", "no telemetry" yokluğunu)."""
    sozler = sozcukler(kosul_metni)
    return not (OLUMSUZ & set(sozler)) and not any(
        _govde(s) != s or ARDIL_OLUMSUZ & set(sozler[i + 1 : i + 2]) for i, s in enumerate(sozler)
    )


def metinde_gecer(is_metni: str, d: Dizi) -> bool:
    """İşin bütün anlamlı sözcükleri (en az iki) adayın metninde olumsuzlanmadan geçiyor mu: hakem
    işi doğrulayıp alıntıyı eksik kopyaladıysa ikinci, sözcüğe dayalı tanık."""
    aranan = _anlamli(is_metni)
    return len(aranan) >= 2 and all(
        any(_ayni_kok(a, _govde(s)) and not _olumsuz_mu(d, i) for i, s in enumerate(d.sozler))
        for a in aranan
    )


class Anis(NamedTuple):
    """Alıntının koşulun sözcüğünü anışı: `var` en az bir kez olumsuzlanmadan; `yok` anıyor ve
    alıntıda olumsuzluk var. Uzun alıntıda ikisi birden olabilir; hiç anmıyorsa ikisi de False."""

    var: bool
    yok: bool


def anis(kosul_metni: str, alinti: str) -> Anis:
    """Koşulun anlamlı sözcüklerinin alıntıdaki yönü (kök toleranslı; CJK'de alt dizi)."""
    d, aranan = dizi(alinti), _anlamli(kosul_metni)
    olumsuz = bool(OLUMSUZ & set(d.sozler))
    if CJK.search(alinti):
        gecer = any(s in "".join(d.sozler) for s in aranan)
        return Anis(gecer and not olumsuz, gecer and olumsuz)
    gecen = [_olumsuz_mu(d, i) for i, s in enumerate(d.sozler)
             if any(_ayni_kok(a, _govde(s)) for a in aranan)]  # fmt: skip
    return Anis(not all(gecen), bool(gecen) and (olumsuz or any(gecen)))


def yonlu(kosul: dict[str, str], denetim: dict[str, str], d: Dizi, ad: str) -> bool:
    """Hakemin met/violated'ı kanıt mı: alıntı geçerli (`gecerli`) ve yönü tutuyor. Zorunlu "met"
    ve istenmeyen "violated" koşulun dediğini, öteki ikisi tersini gösteren alıntı ister. Koşulu
    hiç anmayan alıntı yalnız olumlu bir zorunluyu ya da işi, o da olumsuzluk taşımıyorsa kanıtlar;
    işin "violated"ı (başka tür araç) için alıntı yeter."""
    tur, durum, alinti = kosul["tur"], denetim["s"], denetim["q"]
    if durum not in ("met", "violated"):
        return False
    if (tur, durum) == ("is", "violated"):
        return gecerli(alinti, d, ad)
    olumlu, a = olumlu_kosul(kosul["metin"]), anis(kosul["metin"], alinti)
    if a == Anis(var=False, yok=False):
        sade = olumlu and not OLUMSUZ & set(sozcukler(alinti))
        return tur != "must_not" and durum == "met" and sade and gecerli(alinti, d, ad)
    ister_var = olumlu == ((tur != "must_not") == (durum == "met"))
    return (a.var if ister_var else a.yok) and gecerli(alinti, d, ad, kosullu=True)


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


# Yapım dışlaması ("built with Electron", "written in Python"): README çoğu kez söylemez, GitHub'ın
# dil ve konu alanları söyler. "requires Docker" bunun dışında: docker konusu gerektirme değildir.
SUPHELI = "suspect"  # ihlal olabilir: "kullan"ı engeller, elemez
CELISKI = "conflict"  # ilk bakış kanıtlı, tam README ihlal diyor: "kullan"ı engeller, elemez
YAPIM = re.compile(
    r"\b(?:written|implemented|coded|built|based|made|developed)\s+(?:in|with|on|using)\b", re.I
)
DILLER = frozenset(
    {"python", "rust", "go", "golang", "java", "javascript", "typescript", "node", "node.js",
     "nodejs", "ruby", "php", "c", "c++", "c#", "swift", "kotlin", "scala", "perl", "lua",
     "haskell", "elixir", "dart", "shell", "bash"}
)  # fmt: skip


def yapim_durumu(metin: str, dil: object, konular: Sequence[str]) -> str:
    """İstenmeyen yapım şekli: andığı çatı (dil olmayan sözcük) GitHub konularındaysa "violated";
    andığı dil GitHub dilinin aynısıysa yalnız `SUPHELI` (pyright ve ty'nin GitHub dili Python'dur,
    ikisi de Python'la yazılmamıştır: elemez, doğrulatır); değilse "unknown" (bulunmaması kanıt
    değil). Dil adı konuda aranmaz: Rust'la yazılmış Python denetleyicisinin konusu "python"dur."""
    if not (m := YAPIM.search(metin)):
        return "unknown"
    sozler = {s.strip(".,;") for s in metin[m.end() :].casefold().split()}
    if {s for s in sozler - DILLER if len(s) >= ANLAMLI_EN_AZ} & {k.casefold() for k in konular}:
        return "violated"
    ayni = any(_dil(s) == _dil(str(dil or "")) for s in sozler & DILLER)
    return SUPHELI if ayni else "unknown"


# Lisans koşulu da metinden değil, GitHub'ın lisans alanından (SPDX) belirlenir: kesin bilgidir.
LISANS_AILESI = re.compile(
    r"(agpl|lgpl|gpl|mit|apache|bsd|mpl|isc|unlicense|zlib|0bsd|cc0|wtfpl|eupl|epl)(?=v?\d|[^a-z]|$)"
)
SERBEST = frozenset({"mit", "apache", "bsd", "isc", "unlicense", "zlib", "0bsd", "cc0", "wtfpl"})
KOPYALEFT = frozenset({"agpl", "gpl", "lgpl", "eupl"})
ACIK_KAYNAK = re.compile(r"\b(?:open[- ]source|foss|libre)\b", re.I)
KAPALI_KAYNAK = re.compile(r"\b(?:proprietary|closed[- ]source)\b", re.I)
KESIN_AD = frozenset({"agpl", "gpl", "lgpl"})  # "license" sözü olmadan da lisans demektir


def _istenen_aileler(metin: str) -> set[str]:
    """Koşul metninin andığı lisans aileleri; lisans koşulu değilse boş ("works with Apache")."""
    kucuk = metin.casefold()
    aileler = {m[1] for m in re.finditer(r"(?<![a-z0-9])" + LISANS_AILESI.pattern, kucuk)}
    if "licen" not in kucuk and "copyleft" not in kucuk:
        aileler &= KESIN_AD
    elif re.search(r"permissive|liberal", kucuk):
        aileler |= SERBEST
    if "copyleft" in kucuk:
        aileler |= KOPYALEFT
    return aileler | ({"agpl"} if "gpl" in aileler else set())  # GPL istemeyen AGPL de istemez


def lisans_durumu(metin: str, tur: str, lisans: object) -> str | None:
    """Lisans koşulunun durumu GitHub lisansından: `must` uyuyorsa met, uymuyorsa violated;
    `must_not` tersi; olumsuz yazılmış koşul ("not GPL") tersine okunur. Koşul lisansla ilgili
    değilse ya da lisans bilinmiyorsa (NOASSERTION, yok, ?) None: alıntı kuralı geçerli kalır."""
    aile = LISANS_AILESI.match(str(lisans or "").casefold())
    if aile and (ACIK_KAYNAK if tur == "must" else KAPALI_KAYNAK).search(metin):
        return "met"  # bilinen açık lisans: README "open source" demese de
    istenen = _istenen_aileler(metin)
    if not istenen or aile is None:
        return None
    ters = (tur == "must_not") != bool(OLUMSUZ & set(sozcukler(metin)))
    return "met" if (aile[1] in istenen) != ters else "violated"
