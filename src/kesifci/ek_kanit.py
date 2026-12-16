"""README'si kısa aracın ek kanıtı (hakem için; ağ ve yerel dizin): tanınmış araçların bir kısmı
README'sinde yalnız belge sitesine bağlantı verir (ölçüm 16.12: doğru 148 aracın 13'ü; DokuWiki,
Zotero, Pagefind, mdBook), şartlar README'de kanıtlanamayınca geriye düşüyorlardı. README girişi
`KISA`'dan kısaysa iki kaynak eklenir (`ek_kanit`; `kurallar/hakem.aday_verisi`): kaynak dizinindeki
liste açıklamaları (yerel, istek yok) ve derin koşuda aracın kendi ana sayfası (GitHub'daki
`homepage`; yalnız https, tek sayfa, robots.txt'e uyar). Okunamayan kaynak boş kalır, hata değildir.
Metin güvenilmeyen veridir: README ile aynı çit ve alıntı kuralından geçer."""

import functools
import ipaddress
import urllib.parse
import urllib.robotparser
from html.parser import HTMLParser

from kesifci import kaynak_dizini as kd
from kesifci import kaynaklari as kk
from kesifci._dis import Taranamadi, Uygulanamaz, ag
from kesifci.kurallar.temel import Aday, depo_mu

KISA = 1000  # harf: README girişi bundan kısaysa ek kanıt aranır
SAYFA_AZAMI, SAYFA_SAYISI = 3000, 8  # harf; koşu başına en çok ana sayfa
ATLANAN = {"script", "style", "noscript", "svg", "nav", "footer", "template"}
SATIR_ICI = {"a", "abbr", "b", "code", "em", "i", "kbd", "mark", "small", "span", "strong", "sub"}


class _Duz(HTMLParser):
    """HTML → düz metin: `ATLANAN` öğeler atılır, blok öğesi satır keser (cümlecik sınırı),
    `meta description` başa gelir."""

    def __init__(self) -> None:
        super().__init__()
        self.parcalar: list[str] = []
        self.derinlik = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        oz = dict(attrs)
        if tag == "meta" and oz.get("name") == "description":
            self.parcalar.append(f"{oz.get('content') or ''}\n")
        self.derinlik += tag in ATLANAN
        self.parcalar.append("" if tag in SATIR_ICI else "\n")

    def handle_endtag(self, tag: str) -> None:
        self.derinlik = max(0, self.derinlik - (tag in ATLANAN))
        self.parcalar.append("" if tag in SATIR_ICI else "\n")

    def handle_data(self, data: str) -> None:
        if not self.derinlik:
            self.parcalar.append(data)


def duz_metin(html: str) -> str:
    """Sayfanın düz metni: boş olmayan satırlar ". " ile, en çok `SAYFA_AZAMI` harf."""
    ayiklayici = _Duz()
    ayiklayici.feed(html)
    satirlar = (" ".join(s.split()) for s in "".join(ayiklayici.parcalar).split("\n"))
    return ". ".join(dict.fromkeys(s for s in satirlar if s))[:SAYFA_AZAMI]


def adres(ham: object) -> str | None:
    """Okunacak ana sayfa adresi (http ise https'e çekilir) ya da None: IP, noktasız ad, kapı ya da
    kullanıcı taşıyan adres ve GitHub'ın kendisi okunmaz."""
    parca = urllib.parse.urlsplit(str(ham or "").strip())
    sunucu = parca.hostname or ""
    if parca.scheme not in ("http", "https") or parca.netloc != sunucu or "." not in sunucu:
        return None
    if sunucu.removeprefix("www.") == "github.com" or _ip_mi(sunucu):
        return None
    return urllib.parse.urlunsplit(("https", sunucu, parca.path or "/", parca.query, ""))


def _ip_mi(sunucu: str) -> bool:
    try:
        ipaddress.ip_address(sunucu)
    except ValueError:
        return False
    return True


def _izinli(hedef: str) -> bool:
    """robots.txt bu sayfaya izin veriyor mu (yoksa, 4xx: evet; okunamıyorsa: hayır)."""
    kural = urllib.robotparser.RobotFileParser()
    try:
        kural.parse(kk.https_oku(urllib.parse.urljoin(hedef, "/robots.txt")).splitlines())
    except Taranamadi as hata:
        return 400 <= (hata.http.durum or 0) < 500
    return kural.can_fetch(ag.ISTEMCI, hedef)


def ana_sayfa(aday: Aday) -> str:
    """Aracın ana sayfasının düz metni; adres yok, izin yok ya da okunamadı ise boş."""
    if (hedef := adres(aday.get("ana_sayfa"))) is None:
        return ""
    try:
        return duz_metin(kk.https_oku(hedef)) if _izinli(hedef) else ""
    except kk.HATA:
        return ""


def ekle(adaylar: list[Aday], sayfa: bool) -> int:
    """Kısa README'li depolara `ek_kanit` (liste açıklaması, `sayfa` ise ana sayfa) yazar; kaç
    adayın ek kanıtı olduğunu döndürür."""
    kisa = [a for a in adaylar if depo_mu(a["ad"]) and len(a.get("readme_hakem") or "") < KISA]
    try:
        listede = kd.aciklamalar([a["ad"] for a in kisa]) if kisa and kd.acik() else {}
    except Uygulanamaz:
        listede = {}
    okunan = [functools.partial(ana_sayfa, a) for a in kisa[:SAYFA_SAYISI]] if sayfa else []
    sayfalar = [g.result() for g in kk.eszamanli(okunan)]
    sayfalar += [""] * (len(kisa) - len(sayfalar))
    for a, metin in zip(kisa, sayfalar, strict=True):
        a["ek_kanit"] = "\n".join(m for m in (listede.get(a["ad"].lower()), metin) if m)
    return sum(bool(a["ek_kanit"]) for a in kisa)
