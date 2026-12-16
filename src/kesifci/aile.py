"""Keşifçi'nin model ailesi seçimi, tek yer (sahip 16.12: Codex'in yanına Claude): adım (öneri,
web, hakem) → sıralı aileler (`sirali`). Bir aile cevap vermezse (kullanım sınırı, süre kutusu,
yalıtım yok, bozuk cevap) aynı istem bir kez ötekine gider (`dene`). Sınırı dolan aile süreç
içinde ve diskte (`onbellek_dizini()/aile/<aile>.json`) iletideki bitiş saatine dek, saat
ayrıştırılamazsa `VARSAYILAN_SN` "dolu" sayılır (`neden`): sonraki çağrılar onu boşuna denemez;
bozuk işaret dosyası yok sayılır. Web'in derin kipinde iki aile aynı anda koşar (`esli`): biri
`GEC_KALMA` sn'yi geçer ve öteki hazırsa geç kalanın süreç grubu kapanır, notta yazar. Hangi
adımda hangi ailenin cevap verdiği ve düşenlerin nedeni `sonuc["modeller"]`e (`kaydet`)."""

import json
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, wait
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from omurga.kesif import kaynaklari as kk
from omurga.kesif import onbellek
from omurga.kesif import paketler as kp
from omurga.kesif._dis import Taranamadi, json_oku, vazgec, vazgecilebilir

AILELER = ("codex", "claude")  # öneri ve web'in hızlı kipi bu sırayla
TERS = {"codex": "claude", "claude": "codex"}
HAKEM = ("claude", "codex")  # iki aile de aradıysa yargılayan bu sırayla
VARSAYILAN_SN, AZAMI_SN, GEC_KALMA = 15 * 60, 7 * 24 * 3600, 150
GECICI = "araç çağırdı"  # göz kipinin geçici hatası: aynı istem çoğunlukla ikinci kez geçer
DOLU: dict[str, float] = {}  # aile → bitiş (epoch sn), süreç içi
KILIT = threading.Lock()
SINIR = re.compile(
    r"usage limit|hit your (?:usage )?limit|limit reached|rate.?limit|quota|too many requests", re.I
)
SAAT = re.compile(
    r"(?:try again at|resets?(?: at)?)\s+(?:(?P<ay>[a-z]{3})[a-z]*\.?\s+(?P<gun>\d{1,2})"
    r"(?:st|nd|rd|th)?,?\s+(?:(?P<yil>\d{4}),?\s+)?(?:at\s+)?)?(?P<sa>\d{1,2})(?::(?P<dk>\d{2}))?"
    r"\s*(?P<ogle>[ap]\.?m\b\.?)?(?:\s*\((?P<bolge>[\w/+-]+)\))?",
    re.I,
)
ICINDE = re.compile(r"try again in\s+(?P<sure>(?:\d+\s*[a-z]+[\s,]*(?:and\s+)?)+)", re.I)
BIRIM = {"d": 86400, "h": 3600, "m": 60, "s": 1}
AY_ADLARI = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
AYLAR = {a: i for i, a in enumerate(AY_ADLARI, 1)}
DAMGA = re.compile(r"limit reached\|(\d{10})")  # eski Claude iletisi: "…|<epoch>"


def sirali(adim: str, arayan: Iterable[str] = ()) -> tuple[str, ...]:
    """Adımın aileleri sırasıyla: öneri ve web Codex, sonra Claude; hakem arayanın tersi, iki aile
    de aradıysa `HAKEM` sırası (kalan aile yargılar)."""
    if adim != "hakem":
        return AILELER
    arayan = set(arayan)
    tersler = [TERS[a] for a in sorted(arayan) if a in TERS and TERS[a] not in arayan]
    return tuple(dict.fromkeys([*tersler, *HAKEM]))


def dene[T](
    aileler: Sequence[str], cagir: Callable[[str], T], yok: type[Exception]
) -> tuple[T, str, list[str]]:
    """Aileler sırayla; dolu aile denenmez. Hepsi düştüyse son düşen geçici bir hataysa (`GECICI`:
    model araç çağırmaya kalktı, cevap atıldı) o aileye bir hak daha. (cevap, cevap veren aile,
    düşenlerin "aile: neden" notları); yine düşerse `yok` (nedenler birlikte)."""
    dusen: list[str] = []

    def bir(aile: str) -> T | None:
        try:
            return cagir(aile)
        except yok as hata:
            dusen.append(f"{aile}: {hata}")
            return None

    for aile in aileler:
        if (notu := dolu_notu(aile)) is not None:
            dusen.append(f"{aile}: {notu}")
        elif (cevap := bir(aile)) is not None:
            return cevap, aile, dusen
    son = next((a for a in reversed(aileler) if dolu_notu(a) is None), None)
    if son and GECICI in dusen[-1] and (cevap := bir(son)) is not None:
        return cevap, son, dusen
    raise yok("; ".join(dusen) or "aile yok")


def esli[T](
    aileler: Sequence[str], cagir: Callable[[str], T], yok: type[Exception]
) -> tuple[dict[str, T], list[str]]:
    """Aileler aynı anda (dolu aile denenmez): cevap verenler ve düşenlerin notları (aile
    sırasıyla). Hepsi beklenir; `GEC_KALMA` sn geçtiğinde bir cevap hazırsa bitmeyenlerin süreç
    grubu kapanır (`vazgec`), notta "yetişmedi"."""
    dusen = {a: notu for a in aileler if (notu := dolu_notu(a)) is not None}
    calisan = [a for a in aileler if a not in dusen]
    jeton = {a: threading.Event() for a in calisan}
    hazir: dict[str, T] = {}
    with kk.havuz(len(calisan)) as havuz:
        gelecek = {havuz.submit(_jetonla, jeton[a], cagir, a): a for a in calisan}
        for g in _bekle(set(gelecek), hazir, time.monotonic() + GEC_KALMA):
            try:
                hazir[gelecek[g]] = g.result()
            except (yok, *kk.IC_HATA) as hata:
                dusen[gelecek[g]] = str(hata) if isinstance(hata, yok) else kk.neden(hata)
        for g, a in gelecek.items():
            if not g.done() or (a not in hazir and a not in dusen):
                vazgec(jeton[a])
                dusen[a] = f"{GEC_KALMA} sn'de yetişmedi, bırakıldı"
    return hazir, [f"{a}: {dusen[a]}" for a in aileler if a in dusen]


def _bekle[T](bekleyen: set[Future[T]], hazir: dict[str, T], son: float) -> Iterator[Future[T]]:
    """Biten çağrılar bittikçe; `son`dan sonra bir cevap hazırsa (`hazir`) bekleme biter."""
    while bekleyen and not (hazir and son <= time.monotonic()):
        sure = max(0.0, son - time.monotonic()) if hazir else None
        biten, bekleyen = wait(bekleyen, timeout=sure, return_when=FIRST_COMPLETED)
        yield from biten


def _jetonla[T](jeton: threading.Event, cagir: Callable[[str], T], aile: str) -> T:
    with vazgecilebilir(jeton):
        return cagir(aile)


def neden(aile: str, ileti: str, kota: dict[str, Any] | None = None) -> str:
    """Düşen çağrının kısa notu (ham ileti tabloya girmez: yalnız sınıfı, ör. "codex 1");
    kullanım sınırıysa aile bitişe dek dolu işaretlenir ve not bitişi söyler."""
    dolu = bool(kota and (kota.get("yuzde") or 0) >= 100)  # Claude'un kota olayı
    if not (dolu or SINIR.search(ileti)):
        return ileti.split(":", 1)[0][:80]
    simdi = datetime.now(UTC).astimezone()  # iletideki saat makinenin saatidir
    bitis = bitis_coz(ileti, simdi) or _kota_bitisi(kota, simdi)
    bitis_sn = (bitis or simdi + timedelta(seconds=VARSAYILAN_SN)).timestamp()
    with KILIT:
        DOLU[aile] = bitis_sn
    onbellek.yaz(_yol(aile), json.dumps({"bitis": bitis_sn}))
    return _metin(bitis_sn)


def dolu_notu(aile: str) -> str | None:
    """Aile şu an dolu mu (süreç içi işaret, yoksa disk): "sınır dolu (bitiş …)" ya da None."""
    simdi = time.time()
    with KILIT:
        bitis = DOLU.get(aile)
    if bitis is None or bitis <= simdi:
        bitis = _diskten(aile, simdi)
    return _metin(bitis) if bitis is not None and simdi < bitis else None


def _diskten(aile: str, simdi: float) -> float | None:
    """Diskteki işaret: geçerli ve süresi dolmamışsa bitiş; bozuk dosya silinir (yok sayılır)."""

    def gecerli(metin: str) -> bool:
        try:
            veri = json_oku(metin)
        except Taranamadi:
            return False
        return isinstance(veri, dict) and type(veri.get("bitis")) in (int, float)

    kayit = onbellek.oku(_yol(aile), AZAMI_SN, gecerli)
    bitis = None if kayit is None else float(json_oku(kayit[0])["bitis"])
    if bitis is None or not simdi < bitis <= simdi + AZAMI_SN:
        return None
    with KILIT:
        DOLU[aile] = bitis
    return bitis


def _yol(aile: str) -> Path:
    return kp.onbellek_dizini() / "aile" / f"{aile}.json"


def _metin(bitis: float) -> str:
    yerel = datetime.fromtimestamp(bitis, UTC).astimezone()
    return f"sınır dolu (bitiş {yerel:%d.%m %H:%M})"


def _kota_bitisi(kota: dict[str, Any] | None, simdi: datetime) -> datetime | None:
    """Claude `rate_limit_event`inin sıfırlanma anı (ISO), makul aralıktaysa."""
    try:
        bitis = datetime.fromisoformat(str((kota or {}).get("sifirlanma")))
    except ValueError:
        return None
    return _makul(bitis, simdi)


def _makul(bitis: datetime | None, simdi: datetime) -> datetime | None:
    """Bitiş saat dilimli, gelecekte ve en çok `AZAMI_SN` uzaktaysa kendisi, değilse None."""
    if bitis is None or bitis.tzinfo is None:
        return None
    return bitis if simdi < bitis <= simdi + timedelta(seconds=AZAMI_SN) else None


def bitis_coz(ileti: str, simdi: datetime) -> datetime | None:
    """Sınır iletisindeki bitiş anı (saf; `simdi` saat dilimli): "try again at 4:17 PM", "resets
    2:10pm (Europe/Istanbul)", "try again at Dec 17th, 2026 4:17 PM", "try again in 2 hours 5
    minutes", "…|<epoch>". Saat dilimi verilmezse `simdi`ninki; geçmişte kalan saat ertesi gün.
    Ayrıştırılamaz ya da makul değilse (geçmiş, `AZAMI_SN`'den uzak) None."""
    if damga := DAMGA.search(ileti):
        return _makul(datetime.fromtimestamp(int(damga[1]), UTC), simdi)
    if icinde := ICINDE.search(ileti):
        parcalar = re.findall(r"(\d+)\s*([a-z])", icinde["sure"], re.I)
        saniye = sum(int(n) * BIRIM.get(b.lower(), 0) for n, b in parcalar)
        return _makul(simdi + timedelta(seconds=saniye), simdi) if saniye else None
    saat = SAAT.search(ileti)
    return _makul(_saatten(saat, simdi), simdi) if saat else None


def _saatten(m: re.Match[str], simdi: datetime) -> datetime | None:
    sa, dk, ogle = int(m["sa"]), int(m["dk"] or 0), (m["ogle"] or "").lower()
    gecersiz = (not m["dk"] and not ogle) or (ogle and not 1 <= sa <= 12)
    if gecersiz or sa > 23 or dk > 59:  # saatsiz sayı ("resets 2") ayrıştırılmaz
        return None
    sa = sa % 12 + 12 * ogle.startswith("p") if ogle else sa
    yerel = simdi.astimezone(_bolge(m["bolge"]) or simdi.tzinfo)
    if not m["ay"]:
        aday = yerel.replace(hour=sa, minute=dk, second=0, microsecond=0)
        return aday if aday > yerel else aday + timedelta(days=1)
    if (ay := AYLAR.get(m["ay"][:3].lower())) is None:
        return None
    try:
        aday = yerel.replace(int(m["yil"] or yerel.year), ay, int(m["gun"]), sa, dk, 0, 0)
    except ValueError:
        return None
    return aday if m["yil"] or aday > yerel else aday.replace(year=aday.year + 1)


def _bolge(ad: str | None) -> tzinfo | None:
    """İletideki saat dilimi (IANA adı); yoksa ya da tanınmazsa None (`simdi`nin dilimi)."""
    try:
        return ZoneInfo(ad) if ad and "/" in ad else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def kaydet(sonuc: dict[str, Any], adim: str, aile: str, dusen: Sequence[str] = ()) -> None:
    """Adımın cevap veren ailesi (ya da "-") ve düşenlerin notu `sonuc["modeller"]`e."""
    modeller = sonuc.setdefault("modeller", {})
    modeller[adim] = aile or "-"
    if dusen:
        modeller.setdefault("dusen", {})[adim] = "; ".join(dusen)
