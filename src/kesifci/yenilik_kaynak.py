"""Haftalık yenilik taramasının beslemeleri (I-394; `yenilik` çağırır): GitHub Trending RSS
aynası, HN Show HN (Algolia), Console.dev araç beslemesi, selfh.st haftalık sayısı, This Week in
Rust ve taze katalogun son haftası (yerel dosya). Yalnız resmî besleme ya da API (robots izinli),
nötr istemci adıyla (`_dis.getir`). Besleme metni güvenilmez veridir: XML ayrıştırıcısı yok (DTD
ya da varlık tanımı taşıyan besleme reddedilir, varlık genişletilmez; yalnız HTML'in sabit
kaçışları açılır), sınırlı düzenli ifadeyle başlık, bağlantı, tarih ve depo adresi okunur; gövde
`AZAMI` bayt, madde `MADDE_AZAMI`, sayfa başına depo `DEPO_AZAMI`. Düşen kaynak `Taranamadi` olur
(çağıran nota yazar)."""

import contextlib
import html
import re
import sqlite3
import urllib.parse
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import NamedTuple

from omurga.kesif import katalog as kc
from omurga.kesif._dis import Taranamadi, Uygulanamaz, getir, json_oku
from omurga.kesif.kaynak_okur import guvenli_adres
from omurga.kesif.kurallar.temel import depo_mu

AZAMI, MADDE_AZAMI, PARCA_AZAMI, DEPO_AZAMI = 4 << 20, 100, 200_000, 150  # bayt, adet, harf, adet
TREND = "https://mshibanami.github.io/GitHubTrendingRSS/{donem}/{dil}.xml"
TREND_DILLER = ("all", "python", "typescript", "go", "rust")
HN = "https://hn.algolia.com/api/v1/search?"
HN_PUAN, HN_AZAMI = 20, 200
CONSOLE = "https://console.dev/tools/rss.xml"
SELFHST, SELFHST_SAYI = "https://selfh.st/rss/", re.compile(r"https://selfh\.st/weekly/[\d-]{10}/")
TWIR = "https://this-week-in-rust.org/atom.xml"
TAZE_AZAMI, TAZE_BAYAT = 25, 14  # depo; gün: daha eski son görüntü notta "bayat"
DEPO_ADRESI = re.compile(  # kök adres: ardından çekme isteği, kayıt ya da dosya yolu gelmez
    r"https?://github\.com/([A-Za-z\d-]{1,39})/([\w.-]{1,100})/?(?=[\"'<>\s)#?&]|$)"
)
FORJ = re.compile(
    r"https://(github\.com|gitlab\.com|codeberg\.org)/([\w.-]{1,100})/([\w.-]{1,100})"
)
AYRILMIS = frozenset(  # GitHub'ın kendi yolları: depo sahibi değil
    {"about", "apps", "collections", "features", "marketplace", "orgs", "settings", "sponsors"}
    | {"topics", "trending", "users"}
)


class Okunan(NamedTuple):
    """Bir kaynağın bu koşudaki sonucu: girdi sayısı, GitHub depoları (`sahip/ad`), GitHub dışı
    araçlar (`{ad, link, aciklama}`; bağlantı yalnız `guvenli_adres`) ve not."""

    girdi: int
    depolar: list[str]
    disarida: list[dict[str, str]]
    not_: str = ""


def maddeler(metin: str) -> list[str]:
    """RSS `item` ya da Atom `entry` parçaları (en çok `MADDE_AZAMI`, her biri `PARCA_AZAMI`)."""
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", metin, re.IGNORECASE):
        raise Taranamadi("besleme DTD ya da varlık tanımı taşıyor: okunmadı")
    parcalar = re.split(r"<(?:item|entry)[\s>]", metin)[1:]
    return [p[:PARCA_AZAMI] for p in parcalar[:MADDE_AZAMI]]


def alan(parca: str, ad: str) -> str:
    """Parçadaki ilk `<ad>` öğesinin metni (CDATA soyulur, HTML kaçışı açılır); yoksa boş."""
    m = re.search(rf"<{ad}\b[^>]{{0,200}}>(.{{0,{PARCA_AZAMI}}}?)</{ad}>", parca, re.DOTALL)
    if not m:
        return ""
    return html.unescape(re.sub(r"^\s*<!\[CDATA\[(.*)\]\]>\s*$", r"\1", m.group(1), flags=re.S))


def baglanti(parca: str) -> str:
    """RSS `<link>metin</link>` ya da Atom `<link href="…">`."""
    if link := alan(parca, "link").strip():
        return link
    m = re.search(r'<link\b[^>]{0,200}?href="([^"]{1,500})"', parca)
    return html.unescape(m.group(1)) if m else ""


def tarih(parca: str) -> datetime | None:
    """`pubDate` (RFC 822) ya da `published`/`updated` (ISO); okunamazsa None."""
    try:
        if deger := alan(parca, "pubDate").strip():
            an = parsedate_to_datetime(deger)
        else:
            an = datetime.fromisoformat(alan(parca, "published").strip() or alan(parca, "updated"))
    except (TypeError, ValueError):
        return None
    return an if an.tzinfo else an.replace(tzinfo=UTC)


def depolar_metinden(metin: str) -> list[str]:
    """Metindeki GitHub depo kök adresleri (`sahip/ad`; çekme isteği, kayıt, dosya adresi değil),
    sırası korunmuş tekil, en çok `DEPO_AZAMI`."""
    bulunan = []
    for m in DEPO_ADRESI.finditer(html.unescape(metin)):
        ad = f"{m.group(1)}/{m.group(2).rstrip('.').removesuffix('.git')}"
        if m.group(1).lower() not in AYRILMIS and depo_mu(ad):
            bulunan.append(ad)
    return list(dict.fromkeys(bulunan))[:DEPO_AZAMI]


def _yeni(an: datetime | None, simdi: datetime, gun: int) -> bool:
    """Girdi penceredeki bir günde mi (gün düzeyinde: haftalık sayı saatine göre kaçmasın)."""
    return an is not None and an.date() >= (simdi - timedelta(days=gun)).date()


def trend(gun: int, _simdi: datetime) -> Okunan:
    """Trending aynası (dönem `gun`'e göre); düşen dil notta, hepsi düşerse `Taranamadi`."""
    donem = "daily" if gun <= 1 else "weekly" if gun <= 7 else "monthly"
    girdi, depolar, notlar = 0, [], []
    for dil in TREND_DILLER:
        try:
            parcalar = maddeler(getir(TREND.format(donem=donem, dil=dil), azami=AZAMI))
        except Taranamadi as hata:
            notlar.append(f"{dil}: {hata}"[:80])
            continue
        girdi += len(parcalar)
        depolar += [d for p in parcalar for d in depolar_metinden(baglanti(p))[:1]]
    if len(notlar) == len(TREND_DILLER):
        raise Taranamadi("; ".join(notlar))
    return Okunan(girdi, list(dict.fromkeys(depolar)), [], "; ".join(notlar))


def hn(gun: int, simdi: datetime) -> Okunan:
    """Show HN (Algolia): son `gun` günde `HN_PUAN`+ puanlı GitHub, GitLab ya da Codeberg deposu."""
    filtre = f"created_at_i>{int(simdi.timestamp()) - gun * 86400},points>={HN_PUAN}"
    sorgu = {"tags": "show_hn", "numericFilters": filtre, "hitsPerPage": HN_AZAMI}
    hits = json_oku(getir(HN + urllib.parse.urlencode(sorgu))).get("hits")
    hits = hits[:HN_AZAMI] if isinstance(hits, list) else []
    depolar, disarida = [], []
    for h in (h for h in hits if isinstance(h, dict)):
        m = FORJ.match(str(h.get("url") or ""))
        if not m:
            continue
        ad = f"{m.group(2)}/{m.group(3).removesuffix('.git')}"
        if m.group(1) == "github.com" and depo_mu(ad):
            depolar.append(ad)
        elif m.group(1) != "github.com":  # adres yalnız eşleşen güvenli parçalardan kurulur
            baslik = str(h.get("title") or "").removeprefix("Show HN:").strip()
            kok = f"https://{m.group(1)}/{ad}"
            disarida.append({"ad": f"{m.group(1)}/{ad}", "link": kok, "aciklama": baslik})
    return Okunan(len(hits), list(dict.fromkeys(depolar)), disarida)


def console(gun: int, simdi: datetime) -> Okunan:
    """Console.dev araç seçkisi (sponsor dışı): bağlantı ürün sitesine gider, depo çözülmez."""
    disarida = []
    for p in maddeler(getir(CONSOLE, azami=AZAMI)):
        baslik = alan(p, "title").strip()
        if not _yeni(tarih(p), simdi, gun) or "Sponsor" in f"{baslik} {alan(p, 'category')}":
            continue
        ilk = re.search(r"<p>(.{0,400}?)</p>", alan(p, "description"), re.DOTALL)
        aciklama = re.sub(r"<[^<>]{0,200}>", "", ilk.group(1)) if ilk else ""
        link = baglanti(p)
        disarida.append({"ad": baslik, "link": link if guvenli_adres(link) else "",
                         "aciklama": aciklama})  # fmt: skip
    return Okunan(len(disarida), [], disarida)


def selfhst(gun: int, simdi: datetime) -> Okunan:
    """selfh.st: penceredeki haftalık sayıların sayfasındaki depolar (en çok iki sayı)."""
    parcalar = maddeler(getir(SELFHST, azami=AZAMI))
    sayilar = [baglanti(p).strip() for p in parcalar if _yeni(tarih(p), simdi, gun)]
    sayilar = [s for s in sayilar if SELFHST_SAYI.fullmatch(s)]
    depolar = [d for s in sayilar[:2] for d in depolar_metinden(getir(s, azami=AZAMI))]
    return Okunan(len(sayilar), list(dict.fromkeys(depolar)), [])


def twir(gun: int, simdi: datetime) -> Okunan:
    """This Week in Rust: penceredeki sayıların depoları; beslemedeki sayıların yarısından
    çoğunda geçen bağlantı şablondur (sayı başına değişmeyen), sayılmaz."""
    parcalar = maddeler(getir(TWIR, azami=AZAMI))
    her = [set(depolar_metinden(alan(p, "content") or alan(p, "summary"))) for p in parcalar]
    sablon = {d for d in set().union(*her) if sum(d in h for h in her) * 2 > len(her) > 2}
    secilen = [h for p, h in zip(parcalar, her, strict=True) if _yeni(tarih(p), simdi, gun)]
    return Okunan(len(secilen), sorted(set().union(*secilen) - sablon), [])


def taze(gun: int, simdi: datetime) -> Okunan:
    """Taze katalog (`omurga taze-kur`): son görüntüden önceki `gun` günde itilmiş, arşivsiz en
    yıldızlı `TAZE_AZAMI` depo (katalog dışı: yeni doğan ya da büyüyen); dosya yoksa uygulanamaz."""
    yol = kc.taze_yolu()
    son = kc.meta(yol).get("son_goruntu", "")[:10]
    if not yol.is_file() or not son:
        raise Uygulanamaz("taze katalog yok (omurga taze-kur)")
    sinir = (date.fromisoformat(son) - timedelta(days=gun)).isoformat()
    sql = "SELECT ad FROM repo WHERE pushed_at >= ? AND NOT arsivli ORDER BY yildiz DESC LIMIT ?"
    with contextlib.closing(sqlite3.connect(f"{yol.as_uri()}?mode=ro", uri=True)) as b:
        adlar = [str(s[0]) for s in b.execute(sql, (sinir, TAZE_AZAMI))]
    bayat = (simdi.date() - date.fromisoformat(son)).days > TAZE_BAYAT
    return Okunan(len(adlar), [a for a in adlar if depo_mu(a)], [],
                  f"son görüntü {son}" + (" (bayat)" if bayat else ""))  # fmt: skip
