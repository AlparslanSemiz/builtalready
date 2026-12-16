"""Kaynak dizininin ağ okumaları (`kaynak_kur` çağırır): hub kaydındaki (`hublar.toml`) her
alınan hub parçalara bölünür (`Parca`: bir awesome listesi, bir fmhy sayfası, bir koleksiyon
dosyası); her parça bağımsız indirilir ve satırlarına çevrilir (`kaynak_okur`). Yollar yalnız
resmî API ya da ham repo dosyası: awesome.ecosyste.ms API (anonim saatte 5.000; koşu başına
`Butce`, 429'da `Durdu`), raw.githubusercontent.com, GitHub içerik ve ağaç uçları (çekirdek kota;
arama kotası kullanılmaz), CNCF landscape veri dosyası. Nötr istemci adı; ham cevap diske
yazılmaz. Stack Exchange ayrı modülde (`yigin_dokum`)."""

import csv
import dataclasses
import functools
import io
import re
import time
import urllib.parse
from collections.abc import Callable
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
uyu = time.sleep  # sınamada sahtesi konur


class Durdu(Exception):
    """awesome.ecosyste.ms 429 döndü ya da koşunun istek bütçesi doldu: ilerleme saklı."""


class Parca(NamedTuple):
    """Bağımsız indirilen birim: ilerleme anahtarı, dizindeki hub adı ve adresi, okuyucu."""

    anahtar: str
    hub: str
    adres: str
    oku: Callable[[], list[ko.Satir]]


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


def eco_secim(butce: Butce, ilk: int, buyuk: int) -> list[str]:
    """Yıldıza göre ilk `ilk` ve madde sayısına göre ilk `buyuk` awesome listesinin depo yolu."""
    secilen: dict[str, None] = {}
    for sira, adet in (("stars", ilk), ("projects_count", buyuk)):
        for sayfa in range(1, -(-adet // 100) + 1):
            q = {"per_page": 100, "sort": sira, "order": "desc", "page": sayfa}
            secilen.update(
                dict.fromkeys(liste_yollari(butce.json(f"{ECO}/lists?{urllib.parse.urlencode(q)}")))
            )
    return list(secilen)


def liste_yollari(cevap: list) -> list[str]:
    """Liste dizini cevabından geçerli depo yolları (biçim dışı satır düşer)."""
    urller = (x.get("url") if isinstance(x, dict) else None for x in cevap)
    yollar = (urllib.parse.urlsplit(u).path.strip("/") for u in urller if isinstance(u, str))
    return [y for y in yollar if REPO_ADI.fullmatch(y)]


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


def _liste(yol: str) -> Parca:
    return Parca(f"liste:{yol}", yol, f"https://github.com/{yol}", functools.partial(liste, yol))


def _dosyali(hub: dict[str, Any]) -> list[Parca]:
    """Depo dosyalarından okunan hub'lar: Markdown sayfaları, CSV, ağaçtaki koleksiyon ya da konu
    dosyaları (`kalip`ın ilk grubu dosyanın adı; `sayfa` bölüm adresi kalıbı)."""
    ad, depo, adres = hub["ad"], hub["depo"], hub["adres"]
    if hub["bicim"] == "markdown":
        return [
            Parca(
                f"{ad}:{s}",
                ad,
                adres,
                functools.partial(md_sayfasi, depo, s, adres, hub.get("dislanan", "")),
            )
            for s in hub["dosyalar"]
        ]
    if hub["bicim"] == "csv":
        return [Parca(ad, ad, adres, functools.partial(csv_dosyasi, depo, hub["dosya"], adres))]
    sayfa = hub.get("sayfa", adres) if hub["bicim"] == "koleksiyon" else ""
    eslesen = map(re.compile(hub["kalip"]).fullmatch, agac(depo, hub["kalip"]))
    return [
        Parca(f"{ad}:{m.group(1)}", ad, adres,
              functools.partial(agac_dosyasi, depo, m.group(0), m.group(1), sayfa))
        for m in eslesen if m
    ]  # fmt: skip


def parcalar(hub: dict[str, Any], butce: Butce) -> list[Parca]:
    """Hub kaydının indirilecek parçaları (listeleme isteği gerekiyorsa burada gider)."""
    bicim = hub["bicim"]
    if bicim == "awesome-secim":
        return [_liste(y) for y in eco_secim(butce, hub["ilk"], hub["buyuk"])]
    if bicim == "awesome":
        return [_liste(hub["ad"])]
    if bicim == "awesome-aile":
        return [_liste(y) for y in aile(hub["ad"], hub["desen"])]
    if bicim == "cncf":
        return [Parca(hub["ad"], hub["ad"], hub["adres"], cncf)]
    return _dosyali(hub)
