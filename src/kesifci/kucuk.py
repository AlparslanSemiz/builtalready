"""Ek kanallar ve tek yuva kuralı (deney t12, I-409): ana sıra (GitHub, katalog bm25 × log yıldız,
model) küçük ve yeni aracı gömer. Üç ek kanal yalnız aday ekler: ana katalogda yıldızsız bm25
(`katalog`), taze katalog (`taze`: donmuş katalogda olmayan 10+ yıldızlı depolar,
`katalog.taze_yolu`) ve kaynak dizini (`dizin`, I-408; canlı doğrulanır). Hepsi tek kota
tablosuyla (`KOTA`) ilk `ILK`'in son yerlerine girer (`sec`, `yerlestir`): ilk 3 ve üst sıra
değişmez; birden çok kanalın getirdiği aday tek yer harcar ve yuvaların önüne geçer; adayı
olmayan kanalın yeri ana listede kalır. Hakemli ya da derin koşuda (`havuza`) her kanalın ilk
`HAVUZ_BASI` yeni adayı hakem havuzuna da girer (en çok `HAVUZ_AZAMI`; fazlası ek kanalların
sonundan kesilir) ve dizinin komşuları eklenir. Dosyası olmayan kanal boştur, soruyu ölçülemez
yapmaz."""

import pathlib
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from omurga.kesif import gomme
from omurga.kesif import katalog as kc
from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynaklari as kk
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import kucuk_puan, siralama
from omurga.kesif.kurallar.temel import Aday

KOTA = {"katalog": 0, "taze": 1, "dizin": 2}  # kanal başına yuva (ölçüldü); sıra eşitlikte öncelik
ILK, HAVUZ_BASI, HAVUZ_AZAMI = 10, 5, 20  # ölçülen pencere; hakem havuzuna kanal başına, toplam
ETIKET = "ek kanal"
TAZE_YAS = 90  # gün: taze katalog bundan eskiyse tabloda yenileme uyarısı (kaynak kapanırsa sürer)


def _liste(sorgu: str, yol: pathlib.Path | None) -> list[Aday]:
    """Tek katalog dosyasında yıldızsız arama, küçük araç puanıyla sıralı (`kurallar.kucuk_puan`;
    güncellik dosyanın donma ya da son görüntü tarihine göre); dosya yoksa ya da bozuksa boş."""
    sozluk = kk.sozluk()
    dil, kumeler = siralama.terimler(sorgu, sozluk)[1], siralama.kumeler(sorgu, sozluk)
    try:
        adaylar = kc.katalog_ara(kumeler, dil, yol, kc.YILDIZSIZ)
    except Uygulanamaz:
        return []
    donma = kc.meta(yol).get("son_goruntu", kc.DONMA) if yol else kc.DONMA
    return kucuk_puan.sirala(adaylar, kumeler, date.fromisoformat(donma[:10]))


def kanallar(sorgu: str, sonuc: dict[str, Any], derin: bool = False) -> dict[str, list[Aday]]:
    """Kanal adı → sıralı aday listesi (`KOTA` sırasıyla); dizin kapalıysa yok. Derin koşuda gömme
    (`gomme`; yalnız hakem havuzu). Bozuk ya da kurulu olmayan kanal `uygulanamaz` notuyla düşer."""
    listeler = {"katalog": _liste(sorgu, None), "taze": _liste(sorgu, kc.taze_yolu())}
    tarayicilar: dict[str, Callable[[str], list[Aday]]] = {}
    if kd.acik():
        tarayicilar["dizin"] = kd.aday_listesi
    if derin:
        tarayicilar["gomme"] = lambda s: gomme.tara(s, ILK + kh.HAVUZ)
    for ad, tara in tarayicilar.items():
        try:
            listeler[ad] = tara(sorgu)
        except Uygulanamaz as hata:
            sonuc.setdefault("uygulanamaz", {})[f"kanal {ad}"] = str(hata)[:120]
    return listeler


def sec(ust: set[str], listeler: dict[str, list[Aday]], kota: dict[str, int]) -> list[Aday]:
    """Yuva adayları (saf): her kanalın `ust`'te olmayan ilk `kota` adayı; başka kanalın seçtiği
    aday tek yer harcar (kanal kotasını sonraki adayla doldurur). Çok kanallı aday önde; eşitlikte
    kanal ve kendi sırası. Kaynağa hangi kanallardan geldiği yazılır."""
    secilen: dict[str, tuple[Aday, list[str]]] = {}
    for kanal, liste in listeler.items():
        alinan = 0
        for a in liste:
            anahtar = a["ad"].lower()
            if alinan == kota.get(kanal, 0):
                break
            if anahtar in secilen:
                secilen[anahtar][1].append(kanal)
            elif anahtar not in ust:
                secilen[anahtar] = (a, [kanal])
                alinan += 1
    sirali = sorted(secilen.values(), key=lambda s: -len(s[1]))  # kararlı sıralama
    return [a | {"kaynak": [*a["kaynak"], f"{ETIKET}: {', '.join(k)}"]} for a, k in sirali]


def yerlestir(sirali: list[Aday], yuva: list[Aday]) -> list[Aday]:
    """Yuva adaylarını ilk `ILK`'in son yerlerine koyar (liste kısaysa sonuna); aday aşağıda
    zaten varsa oradaki zengin satır taşınır, kaynağına kanal notu eklenir."""
    alt = {a["ad"].lower(): a for a in sirali[ILK:]}
    tasinan = []
    for a in yuva:
        eski = alt.get(a["ad"].lower())
        tasinan.append(eski | {"kaynak": [*eski["kaynak"], a["kaynak"][-1]]} if eski else a)
    adlar = {a["ad"].lower() for a in yuva}
    kalan = [a for a in sirali if a["ad"].lower() not in adlar]
    yer = min(len(kalan), ILK - len(yuva))
    return kalan[:yer] + tasinan + kalan[yer:]


def _hazirla(listeler: dict[str, list[Aday]], ust: set[str], sonuc: dict[str, Any]) -> None:
    """Seçilebilecek ilk adaylar (kota + `HAVUZ_BASI`): katalog adayına bayat ölçü (ağsız), dizin
    adayına canlı doğrulama (`kaynak_dizini.dogrula`; GitHub'da 404 dönen düşer)."""
    for kanal, liste in listeler.items():
        bas = [a for a in liste if a["ad"].lower() not in ust][: KOTA.get(kanal, 0) + HAVUZ_BASI]
        if kanal == "dizin":
            listeler[kanal] = kd.dogrula(bas, sonuc) if bas else []
        else:
            kc.katalogdan_doldur({a["ad"].lower(): a for a in bas}, ())
            listeler[kanal] = bas


def ekle(sonuc: dict[str, Any], sorgu: str, havuz: bool, derin: bool = False) -> None:
    """Ürün kapısı (`once_var_mi.tara`): yuvalar; `havuz` (hakemli ya da derin koşu) açıkken kanal
    adayları hakem havuzuna (`havuza`) ve dizin komşuları (`kaynak_dizini.komsu_ekle`); `derin`
    gömme kanalını da açar (yalnız havuz)."""
    listeler = kanallar(sorgu, sonuc, derin)
    ust = {a["ad"].lower() for a in sonuc["adaylar"][:ILK]}
    _hazirla(listeler, ust, sonuc)
    sonuc["adaylar"] = yerlestir(sonuc["adaylar"], sec(ust, listeler, KOTA))
    if "dizin" in listeler:
        sonuc["bakilan_kaynaklar"].append("kaynak-dizini")
        kd.liste_sayilari(sonuc["adaylar"])
    if havuz:
        havuza(sonuc, listeler)
        kd.komsu_ekle(sonuc)


def havuza(sonuc: dict[str, Any], listeler: dict[str, list[Aday]]) -> None:
    """Her kanalın listede olmayan ilk `HAVUZ_BASI` adayı listenin sonuna ve hakem havuzuna
    (`kanal_havuz`): havuzun ana parçasında (ilk `hakem.HAVUZ`) olmayanlar; listede aşağıdaysa
    satırı yerinde kalır. Toplam `HAVUZ_AZAMI`'yı aşarsa son kanalların sonu kesilir (ana liste
    değil)."""
    havuzda = {a["ad"].lower() for a in sonuc["adaylar"][: kh.HAVUZ]}
    listede = {a["ad"].lower() for a in sonuc["adaylar"]}
    ekler: list[Aday] = []
    for liste in listeler.values():
        yeni = [a for a in liste if a["ad"].lower() not in havuzda][:HAVUZ_BASI]
        havuzda |= {a["ad"].lower() for a in yeni}
        ekler += yeni
    ekler = ekler[:HAVUZ_AZAMI]
    sonuc["adaylar"] += [
        a | {"kaynak": [*a["kaynak"], ETIKET]} for a in ekler if a["ad"].lower() not in listede
    ]
    sonuc["kanal_havuz"] = [a["ad"] for a in ekler]


def taze_notu(bugun: date | None = None) -> list[str]:
    """Tablo satırı: taze katalogun üretim tarihi ve yaşı; `TAZE_YAS` günden eskiyse uyarı. Kaynak
    (ClickHouse play) kapanırsa araç eski dosyayla sürer; dosya yoksa satır yok."""
    try:
        tarih = date.fromisoformat(kc.meta(kc.taze_yolu()).get("tarih", ""))
    except ValueError:
        return []
    yas = ((bugun or datetime.now(UTC).date()) - tarih).days
    uyari = f"; {TAZE_YAS} günden eski, yenile: omurga taze-kur" if yas > TAZE_YAS else ""
    return [f"Taze katalog: {tarih} ({yas} gün{uyari}); veri: {kc.TAZE_ATIF}"]
