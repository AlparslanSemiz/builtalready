"""Kaynak dizininin (I-408) saf okuyucuları: indirilmiş derleme metnini ortak satıra çevirir
(`Satir`: bölüm yolu, bölüm adresi, ad, adres, açıklama). Biçimler: awesome.ecosyste.ms liste
maddesi, Markdown liste (README, fmhy), CNCF landscape `full.json` maddesi, düz YAML (GitHub
Explore koleksiyonu ve konusu, OSS Insight koleksiyonu; yalnız `anahtar: değer` ve `- madde`
satırları, YAML yükleyicisi gerekmez), CSV satırı, Stack Exchange sorusu. Girdi güvenilmeyen
veridir: yalnız metin olarak ayrıştırılır, boyut ve satır sınırlıdır, yalnız http(s) adres
alınır; hiçbir şey çalıştırılmaz ya da talimat sayılmaz. G/Ç yok."""

import html
import re
import urllib.parse
from collections.abc import Iterator
from typing import Any, NamedTuple

from omurga.kesif.kurallar.temel import REPO_ADI
from omurga.kesif.tarif import github_adi

METIN_AZAMI, SATIR_AZAMI, BAYT_AZAMI = 400, 50_000, 4 << 20  # tek alan, tek belge
SATIR_BOYU = 4096  # satır başına harf: kalıplar doğrusal, bu sınır ayrıca işi satır başına sınırlar
# Kalıplar doğrusal (ReDoS): her tekrar komşu sınırı aşamaz ya da sınırlı ve geri dönüşsüzdür
BASLIK = re.compile(r"^(#{1,6})\s+(.*)$")  # sondaki boşluk ve # kodda atılır (`_baslik`)
MADDE = re.compile(r"^\s*(?:(?:[-*+]|\d+\.|\|)\s|<(?:details|li|tr|td)\b)")  # HTML: best-of
BAG = re.compile(
    r"!?\[([^\[\]]{0,300})\]\(\s{0,20}<?(https?://[^()\[\]\s<>]{1,500}+)>?[^()\n]{0,300}+\)"
)
ISARET = re.compile(r"<[^<>]*>|[*_`|]+|\s/\s*$")
ETIKET = re.compile(r"<[^<>]+>")
HTML_BAG = re.compile(  # bağlantı yazısı başka bağlantıya geçmez, en çok 300 harf
    r'<a\s[^<>]{0,300}?href="(https?://[^"<>\s]{1,500})"[^<>]{0,300}>'
    r"((?:[^<]|<(?!/?a\b)){0,300}+)</a>",
    re.I,
)
ONCUL = re.compile(r"^[^\w(]+")  # başlık başındaki süs (►, ▷, emoji)
UST_ALAN = re.compile(r"\.(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")  # harfli: IP ve sayısal host değil
YAML_ANAHTAR = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")
YAML_MADDE = re.compile(r"^\s*-\s+(.+)$")
GENEL = frozenset({  # araç adı olmayan bağlantı yazıları (dizindeki en sık yazılardan)
    "paper", "pub", "github", "gitlab", "pypi", "conda", "npm", "view", "here", "repo", "website",
    "pdf", "twitter", "arxiv", "link", "source", "source code", "code", "demo", "docs",
    "documentation", "homepage", "home", "download", "app store", "play store", "blog", "video",
    "slides", "project", "official", "官网", "地址", "web", "site", "more", "details",
})  # fmt: skip
# Kişisel yıldız dökümü (`starred` gibi araçların "Awesome Stars" çıktısı): bağımsız liste sayılmaz
YILDIZ_ADI = re.compile(r"(?:^|[-_.])(?:stars?|starred)(?:$|[-_.])", re.I)
YILDIZ_BASLIGI = re.compile(r"^\W*(?:awesome\s+|my\s+)?(?:github\s+)?stars\b|\bstarred\b", re.I)
GURULTU = ("shields.io", "badge", "stackexchange.com", "stackoverflow.com", "sstatic.net",
           "imgur.com", "wikipedia.org", "web.archive.org")  # fmt: skip


class Satir(NamedTuple):
    """Dizinin ortak satırı: hangi bölümde (yol ve adresi), hangi araç (ad, adres), açıklaması."""

    bolum: str
    bolum_adres: str
    ad: str
    adres: str
    aciklama: str


def duz(metin: object, azami: int = METIN_AZAMI) -> str:
    """Markdown ya da HTML parçasının düz metni: bağlantı yerine yazısı, etiket ve işaret düşer."""
    if not isinstance(metin, str):
        return ""
    yazi = ISARET.sub(" ", BAG.sub(r"\1", html.unescape(ETIKET.sub(" ", metin))))
    return " ".join(yazi.split()).strip(" -–—:")[:azami]


def capa(baslik: str) -> str:
    """GitHub başlık çapası (küçük harf, harf-rakam-tire, boşluk tire)."""
    return re.sub(r"[^\w\- ]", "", baslik.lower()).strip().replace(" ", "-")


def http_mi(adres: object) -> bool:
    """Adres http(s) ve hostlu mu; rozet, Stack Exchange iç ve görsel barındırıcı değil mi."""
    if not isinstance(adres, str) or len(adres) > 500:
        return False
    try:
        parca = urllib.parse.urlsplit(adres)
    except ValueError:
        return False
    host = (parca.hostname or "").lower()
    return parca.scheme in {"http", "https"} and bool(host) and not any(g in host for g in GURULTU)


def guvenli_adres(adres: object) -> bool:
    """Doğrulanmamış (GitHub dışı) adres çıktıya bağlantı olarak girebilir mi: `https`, kullanıcı
    bilgisi ve port yok, host harfli üst alan adı taşıyor (IP ve sayısal host biçimleri elenir) ve
    localhost değil; ters bölü, boşluk, tırnak, ayraç (Markdown bağlantısını kırar) ya da denetim
    karakteri yok."""
    if not isinstance(adres, str) or len(adres) > 500 or not adres.isprintable():
        return False
    if any(k in adres for k in '\\ <>"`()[]'):
        return False
    try:
        parca = urllib.parse.urlsplit(adres)
    except ValueError:
        return False
    host = parca.hostname or ""  # netloc yalnız host: kullanıcı bilgisi ve port yok
    return (parca.scheme == "https" and parca.netloc.lower() == host
            and bool(UST_ALAN.search(host)) and not host.endswith(".localhost"))  # fmt: skip


def gorunen_ad(adres: str) -> str:
    """GitHub dışı aracın görünen adı: host (www. düşer) ve yol, en çok 80 harf; yol varsa sonu
    "/" (`sahip/ad` biçimine benzeyip GitHub deposu sanılmasın)."""
    parca = urllib.parse.urlsplit(adres.strip())
    yol = parca.path.strip("/")
    return f"{(parca.hostname or '').removeprefix('www.')}{f'/{yol}/' if yol else ''}"[:80]


def anahtar(adres: str) -> str:
    """Aracın kimliği: GitHub deposuysa `sahip/ad`, değilse host (www. düşer), yol ve sorgu
    (`?id=` farklı sayfadır), küçük harf."""
    if depo := github_adi(adres):
        return depo
    parca = urllib.parse.urlsplit(adres.strip())
    host = (parca.hostname or "").lower().removeprefix("www.")
    sorgu = f"?{parca.query}" if parca.query else ""
    return f"{host}{parca.path.rstrip('/')}{sorgu}".lower()


def markdown(metin: str, kok: str, dislanan: re.Pattern[str] | None = None) -> Iterator[Satir]:
    """Markdown listesinin bağlantılı madde ve tablo satırları; bölüm yolu başlıklardan. Kod
    blokları atlanır; `dislanan` bölüm yoluna uyan satırlar alınmaz (ör. fmhy'nin indirme
    bölümleri). Adres satırdaki ilk http(s) bağlantısı; yanında GitHub deposu varsa o kalır."""
    yol: list[str] = []
    kod = False
    for satir in _satirlar(metin):
        if satir.lstrip().startswith("```"):
            kod = not kod
        elif kod:
            continue
        elif m := BASLIK.match(satir):
            seviye = len(m.group(1))
            yol = [
                *yol[: seviye - 1],
                *[""] * (seviye - 1 - len(yol)),
                ONCUL.sub("", duz(_baslik(m.group(2)), 80)),
            ]
        elif MADDE.match(satir) and (bag := _ilk_bag(satir)):
            bolum = " › ".join(b for b in yol if b)
            if dislanan is None or not dislanan.search(bolum):
                adres = f"https://github.com/{d}" if (d := github_adi(satir)) else bag[1]
                son = next((b for b in reversed(yol) if b), "")
                kalan = satir[satir.find(bag[1]) + len(bag[1]) :].lstrip(')*>"')
                yield Satir(bolum, f"{kok}#{capa(son)}" if son else kok, duz(bag[0], 120),
                            adres, duz(kalan))  # fmt: skip


def _satirlar(metin: str) -> list[str]:
    """Belgenin ilk `SATIR_AZAMI` satırı (`BAYT_AZAMI` harfinden), her biri `SATIR_BOYU`'nda
    kesilmiş."""
    return [s[:SATIR_BOYU] for s in metin[:BAYT_AZAMI].splitlines()[:SATIR_AZAMI]]


def _baslik(metin: str) -> str:
    """Başlık metninin sonundaki boşluk ve kapatıcı `#` işaretleri (kalıpsız: doğrusal)."""
    i = len(metin)
    while i and (metin[i - 1].isspace() or metin[i - 1] == "#"):
        i -= 1
    return metin[:i]


def _ilk_bag(satir: str) -> tuple[str, str] | None:
    """Satırın adlı ilk http(s) bağlantısı (yazı, adres); rozet, görsel ve genel yazılı ("paper",
    "GitHub", "PyPI") bağlantı değil: o satır araç adı taşımıyorsa alınmaz."""
    baglar = [(m.start(), m.group(1), m.group(2)) for m in BAG.finditer(satir)
              if not m.group(0).startswith("!")]  # fmt: skip
    baglar += [(m.start(), duz(m.group(2), 120), m.group(1)) for m in HTML_BAG.finditer(satir)]
    for _, ham_yazi, adres in sorted(baglar):
        yazi = ham_yazi.strip().lstrip("[").strip()
        if http_mi(adres) and yazi and not genel_mi(yazi):
            return yazi, adres
    return None


def yildiz_dokumu_mu(hub: str, kokler: dict[str, int]) -> bool:
    """Hub kişisel yıldız dökümü mü (bağımsız liste sayılmaz; genel kural, ad listesi yok): depo
    adında stars/starred sözü ya da araç satırlarının çoğu "Awesome Stars", "… Starred …" gibi bir
    kök başlık altında (`kokler`: kök başlık → satır sayısı)."""
    yildizli = sum(n for kok, n in kokler.items() if YILDIZ_BASLIGI.search(kok))
    return bool(YILDIZ_ADI.search(hub.rsplit("/", 1)[-1])) or 2 * yildizli > sum(kokler.values())


def genel_mi(yazi: str) -> bool:
    """Bağlantı yazısı araç adı değil, genel bir etiket mi (`GENEL`; süs işareti düşer)."""
    return ONCUL.sub("", yazi.lower()).strip(" .:") in GENEL


def cncf(madde: Any) -> Satir | None:  # güvenilmeyen JSON nesnesi
    """CNCF landscape maddesi: birincil depo ya da ana sayfa; bölüm kategori › alt kategori."""
    if not isinstance(madde, dict):
        return None
    depolar = madde.get("repositories")
    birincil = [d.get("url") for d in depolar if isinstance(d, dict)] if isinstance(
        depolar, list) else []  # fmt: skip
    adres = next((a for a in [*birincil, madde.get("homepage_url")] if http_mi(a)), None)
    if not adres:
        return None
    bolum = " › ".join(duz(madde.get(a), 80) for a in ("category", "subcategory"))
    return Satir(bolum, "https://landscape.cncf.io/", duz(madde.get("name"), 120) or adres,
                 adres, duz(madde.get("description")))  # fmt: skip


def duz_yaml(metin: str) -> tuple[dict[str, str | list[str]], str]:
    """Düz YAML ya da ön bilgili Markdown: (`anahtar: değer` ve `- madde` listeleri, gövde).
    İç içe yapı, çapa ya da etiket yorumlanmaz: yalnız metin."""
    satirlar = _satirlar(metin)
    onbilgi = satirlar[:1] == ["---"]
    son = satirlar.index("---", 1) if onbilgi and "---" in satirlar[1:] else len(satirlar)
    alanlar: dict[str, str | list[str]] = {}
    acik = ""
    for satir in satirlar[int(onbilgi) : son]:
        if m := YAML_ANAHTAR.match(satir):
            acik, deger = m.group(1), m.group(2).strip().strip("'\"")
            alanlar[acik] = deger if deger else []
        elif (m := YAML_MADDE.match(satir)) and isinstance(alanlar.get(acik), list):
            liste = alanlar[acik]
            if isinstance(liste, list):
                liste.append(m.group(1).strip().strip("'\""))
    return alanlar, "\n".join(satirlar[son + 1 :]) if onbilgi else ""


def koleksiyon(metin: str, adres: str, ad: str) -> list[Satir]:
    """GitHub Explore ya da OSS Insight koleksiyonu: her madde (depo ya da adres) bir satır;
    bölüm koleksiyonun adı, açıklama koleksiyonun anlatımı."""
    alanlar, govde = duz_yaml(metin)
    baslik = alanlar.get("display_name") or alanlar.get("name") or ad
    maddeler = alanlar.get("items")
    aciklama = duz(govde)
    satirlar = []
    for madde in maddeler if isinstance(maddeler, list) else []:
        hedef = f"https://github.com/{madde}" if REPO_ADI.fullmatch(madde) else madde
        if http_mi(hedef):
            satirlar.append(Satir(duz(str(baslik), 80), adres, madde[:120], hedef, aciklama))
    return satirlar


def konu(metin: str, ad: str) -> Satir:
    """GitHub Explore konusu: konu sayfası bir maden adresidir (araç değil)."""
    alanlar, govde = duz_yaml(metin)
    baslik = duz(str(alanlar.get("display_name") or ad), 80)
    kisa = alanlar.get("short_description")
    adres = f"https://github.com/topics/{ad}"
    return Satir(baslik, adres, baslik, adres, duz(f"{kisa or ''} {govde}"))


def csv_satiri(alanlar: dict[str, str], kok: str) -> Satir | None:
    """toolleeo/cli-apps CSV satırı (category, name, homepage, git, description)."""
    adres = next((a for a in (alanlar.get("git"), alanlar.get("homepage")) if http_mi(a)), None)
    if not adres:
        return None
    bolum = duz(alanlar.get("category"), 80)
    return Satir(bolum, f"{kok}#{capa(bolum)}", duz(alanlar.get("name"), 120) or adres, adres,
                 duz(alanlar.get("description")))  # fmt: skip


def soru(veri: Any, oy_en_az: int = 1) -> list[Satir]:  # güvenilmeyen JSON nesnesi
    """Stack Exchange sorusu: başlık ve gövdenin düz metni ihtiyaç dilidir; puanı ≥ `oy_en_az`
    cevapların bağlantıları araçtır. İlk satır sorunun kendisi (maden adresi, ad = başlık).
    Kullanıcı adı ve kişisel alan okunmaz."""
    link = veri.get("link") if isinstance(veri, dict) else None
    if not isinstance(veri, dict) or not str(link).startswith("https://") or len(str(link)) > 500:
        return []
    baslik, govde = duz(veri.get("title"), 200), duz(veri.get("body"), 600)
    satirlar = [Satir(baslik, str(link), baslik, str(link), govde)]
    cevaplar = veri.get("answers")
    for cevap in cevaplar if isinstance(cevaplar, list) else []:
        puan, metin = (cevap.get("score"), cevap.get("body")) if isinstance(cevap, dict) else (
            None, None)  # fmt: skip
        if not isinstance(puan, int) or puan < oy_en_az or not isinstance(metin, str):
            continue
        for ham_adres, yazi in HTML_BAG.findall(metin[:BAYT_AZAMI]):
            if http_mi(adres := html.unescape(ham_adres)):
                ad = duz(yazi, 120) or adres
                satirlar.append(Satir(baslik, str(link), ad, adres, f"{baslik} {govde}"))
    return satirlar
