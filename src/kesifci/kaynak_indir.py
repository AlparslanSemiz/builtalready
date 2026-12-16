"""Kaynak dizininin ağ okumaları (`kaynak_kur` çağırır): hub kaydındaki (`hublar.toml`) her
alınan hub parçalara bölünür (`Parca`: bir awesome listesi, bir fmhy sayfası, bir koleksiyon
dosyası); her parça bağımsız indirilir ve satırlarına çevrilir (`kaynak_okur`). Yollar yalnız
resmî API ya da ham repo dosyası: awesome.ecosyste.ms API (anonim saatte 5.000; koşu başına
`Butce`, 429'da `Durdu`), raw.githubusercontent.com, GitHub içerik ve ağaç uçları (çekirdek kota;
arama kotası kullanılmaz), CNCF landscape veri dosyası. Her parça deposunun son itme tarihini
taşır (`Parca.itme`; awesome listelerinde liste dizininden bedava, ötekilerde depo başına tek
çekirdek istek): artımlı koşu yalnız indirildiğinden sonra itilen parçayı yeniden çeker. Nötr
istemci adı; ham cevap diske yazılmaz. İtme tarihi olmayan CNCF verisi haftada bir yeniden
çekilir (`TAZE_GUN`). Stack Exchange ayrı modülde (`yigin_dokum`)."""

import csv
import dataclasses
import functools
import io
import re
import time
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from omurga.kesif import kaynak_okur as ko
from omurga.kesif._dis import Taranamadi, getir, github, json_oku
from omurga.kesif.kurallar.temel import REPO_ADI

ECO = "https://awesome.ecosyste.ms/api/v1"
RAW = "https://raw.githubusercontent.com"
CNCF = "https://landscape.cncf.io/data/full.json"
BASLIK = {"User-Agent": "need-index/1", "Accept": "application/json"}  # tarayıcı UA'sı 402 döner
SAYFA_AZAMI, DOSYA_AZAMI = 64 << 20, 16 << 20  # liste dizini sayfası 10+ MB olabiliyor
BEKLEME, HAM_BEKLEME, CSV_AZAMI = 0.4, 0.15, 20_000  # sn, sn, satır
TAZE_GUN = 7  # itme tarihi olmayan parça (CNCF) bu kadar günden eskiyse yeniden çekilir
uyu = time.sleep  # sınamada sahtesi konur


class Durdu(Exception):
    """awesome.ecosyste.ms 429 döndü ya da koşunun istek bütçesi doldu: ilerleme saklı."""


class Parca(NamedTuple):
    """Bağımsız indirilen birim: ilerleme anahtarı, dizindeki hub adı ve adresi, okuyucu, deposunun
    son itme tarihi (ISO; bilinmiyorsa boş)."""

    anahtar: str
    hub: str
    adres: str
    oku: Callable[[], list[ko.Satir]]
    itme: str = ""


@dataclasses.dataclass
class Butce:
    """Tek koşunun awesome.ecosyste.ms istek sayacı; her istekten sonra `BEKLEME`."""

    azami: int
    sayac: int = 0
    durdu: str = ""  # bir kez durunca bu koşuda başka istek gitmez

    def json(self, url: str, tur: type = list) -> Any:  # güvenilmeyen JSON: şekli çağıran doğrular
        """JSON cevabı; bütçe doluysa ya da 429'da `Durdu` (sonraki çağrılar da)."""
        if self.sayac >= self.azami and not self.durdu:
            self.durdu = f"istek bütçesi doldu ({self.azami})"
        if self.durdu:
            raise Durdu(self.durdu)
        self.sayac += 1
        try:
            return json_oku(getir(url, BASLIK, SAYFA_AZAMI), tur)
        except Taranamadi as hata:
            if "429" in str(hata):
                self.durdu = f"429 ({self.sayac}. istek)"
                raise Durdu(self.durdu) from hata
            raise
        finally:
            uyu(BEKLEME)


def eco_secim(butce: Butce, ilk: int, buyuk: int) -> dict[str, str]:
    """Yıldıza göre ilk `ilk` ve madde sayısına göre ilk `buyuk` awesome listesi: depo yolu → son
    itme tarihi."""
    secilen: dict[str, str] = {}
    for sira, adet in (("stars", ilk), ("projects_count", buyuk)):
        for sayfa in range(1, -(-adet // 100) + 1):
            q = {"per_page": 100, "sort": sira, "order": "desc", "page": sayfa}
            secilen |= liste_yollari(butce.json(f"{ECO}/lists?{urllib.parse.urlencode(q)}"))
    return secilen


def liste_yollari(cevap: list) -> dict[str, str]:
    """Liste dizini cevabından geçerli depo yolu → son itme tarihi (yoksa boş; biçim dışı satır
    düşer)."""
    yollar = {}
    for x in cevap:
        url, depo = (x.get("url"), x.get("repository")) if isinstance(x, dict) else (None, None)
        yol = urllib.parse.urlsplit(url).path.strip("/") if isinstance(url, str) else ""
        itme_ = depo.get("pushed_at") if isinstance(depo, dict) else None
        if REPO_ADI.fullmatch(yol):
            yollar[yol] = itme_ if isinstance(itme_, str) else ""
    return yollar


def itme(depo: str) -> str:
    """Deponun son itme tarihi (tek çekirdek istek); okunamazsa boş (parça olduğu gibi kalır)."""
    try:
        return str(json_oku(github(f"repos/{depo}")).get("pushed_at") or "")
    except Taranamadi:
        return ""


def liste(depo: str) -> list[ko.Satir]:
    """Bir awesome listesinin README'si (GitHub içerik ucu, çekirdek kota), Markdown satırları."""
    try:
        return list(
            ko.markdown(github(f"repos/{depo}/readme", ham=True), f"https://github.com/{depo}")
        )
    finally:
        uyu(HAM_BEKLEME)


def ham(depo: str, yol: str) -> str:
    """Depodaki dosyanın ham metni (varsayılan dal)."""
    try:
        return getir(f"{RAW}/{depo}/HEAD/{urllib.parse.quote(yol)}", None, DOSYA_AZAMI)
    finally:
        uyu(HAM_BEKLEME)


def agac(depo: str, kalip: str) -> list[str]:
    """Depo ağacında `kalip`a (tam eşleşme) uyan dosya yolları (tek çekirdek istek)."""
    veri = json_oku(github(f"repos/{depo}/git/trees/HEAD", {"recursive": 1}))
    dugumler = veri.get("tree") if isinstance(veri.get("tree"), list) else []
    yollar = (d.get("path") for d in dugumler if isinstance(d, dict))
    return [y for y in yollar if isinstance(y, str) and re.fullmatch(kalip, y)]


def aile(depo: str, desen: str) -> list[str]:
    """Ailenin kök README'sinin bağladığı `sahip/<desen>…` depoları (ör. best-of-*)."""
    bulunan = re.findall(
        rf"github\.com/([\w.-]+/{re.escape(desen)}[\w.-]*)", ham(depo, "README.md")
    )
    return list(dict.fromkeys(d for d in bulunan if REPO_ADI.fullmatch(d)))


def cncf() -> list[ko.Satir]:
    """CNCF landscape maddeleri."""
    veri = json_oku(getir(CNCF, BASLIK, DOSYA_AZAMI))
    maddeler = veri.get("items") if isinstance(veri.get("items"), list) else []
    return [s for m in maddeler if (s := ko.cncf(m))]


def csv_dosyasi(depo: str, yol: str, kok: str) -> list[ko.Satir]:
    """CSV derlemesi (başlık satırlı), en çok `CSV_AZAMI` satır."""
    okuyucu = csv.DictReader(io.StringIO(ham(depo, yol)))
    satirlar = (ko.csv_satiri(s, kok) for _, s in zip(range(CSV_AZAMI), okuyucu, strict=False))
    return [s for s in satirlar if s]


def md_sayfasi(depo: str, sayfa: str, kok: str, dislanan: str) -> list[ko.Satir]:
    """Depodaki `docs/<sayfa>.md` Markdown derlemesi; `dislanan` bölümler alınmaz."""
    desen = re.compile(dislanan) if dislanan else None
    return list(ko.markdown(ham(depo, f"docs/{sayfa}.md"), f"{kok}{sayfa}", desen))


def agac_dosyasi(depo: str, dosya: str, isim: str, sayfa: str) -> list[ko.Satir]:
    """Ağaçtan gelen tek dosya: konu (`sayfa` boş) ya da koleksiyon (bölüm adresi `sayfa`)."""
    metin = ham(depo, dosya)
    return ko.koleksiyon(metin, sayfa.format(isim), isim) if sayfa else [ko.konu(metin, isim)]


def _gun_once(gun: int) -> str:
    """`gun` gün önceki tarih (ISO): itme tarihi olmayan parçanın yerine (`TAZE_GUN`)."""
    return (datetime.now(UTC).date() - timedelta(days=gun)).isoformat()


def _liste(yol: str, itme_: str) -> Parca:
    adres = f"https://github.com/{yol}"
    return Parca(f"liste:{yol}", yol, adres, functools.partial(liste, yol), itme_)


def _dosyali(hub: dict[str, Any]) -> list[Parca]:
    """Depo dosyalarından okunan hub'lar: Markdown sayfaları, CSV, ağaçtaki koleksiyon ya da konu
    dosyaları (`kalip`ın ilk grubu dosyanın adı; `sayfa` bölüm adresi kalıbı)."""
    ad, depo, adres, son = hub["ad"], hub["depo"], hub["adres"], itme(hub["depo"])
    if hub["bicim"] == "markdown":
        dislanan = hub.get("dislanan", "")
        return [Parca(f"{ad}:{s}", ad, adres,
                      functools.partial(md_sayfasi, depo, s, adres, dislanan), son)
                for s in hub["dosyalar"]]  # fmt: skip
    if hub["bicim"] == "csv":
        oku = functools.partial(csv_dosyasi, depo, hub["dosya"], adres)
        return [Parca(ad, ad, adres, oku, son)]
    sayfa = hub.get("sayfa", adres) if hub["bicim"] == "koleksiyon" else ""
    eslesen = map(re.compile(hub["kalip"]).fullmatch, agac(depo, hub["kalip"]))
    return [
        Parca(f"{ad}:{m.group(1)}", ad, adres,
              functools.partial(agac_dosyasi, depo, m.group(0), m.group(1), sayfa), son)
        for m in eslesen if m
    ]  # fmt: skip


def parcalar(hub: dict[str, Any], butce: Butce) -> list[Parca]:
    """Hub kaydının indirilecek parçaları (listeleme isteği gerekiyorsa burada gider)."""
    bicim = hub["bicim"]
    if bicim == "awesome-secim":
        return [_liste(y, t) for y, t in eco_secim(butce, hub["ilk"], hub["buyuk"]).items()]
    if bicim in ("awesome", "awesome-aile"):
        yollar = aile(hub["ad"], hub["desen"]) if bicim == "awesome-aile" else [hub["ad"]]
        return [_liste(y, itme(y)) for y in yollar]
    if bicim == "cncf":  # veri her gün yeniden üretilir, itme tarihi yok: `TAZE_GUN`de bir
        return [Parca(hub["ad"], hub["ad"], hub["adres"], cncf, _gun_once(TAZE_GUN))]
    return _dosyali(hub)
