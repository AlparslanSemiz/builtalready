"""Kaynak dizininin (`kaynak_dizini`) ürüne katılması (I-408; `once_var_mi.tara` çağırır):
`yuvala` (listede olmayan ilk iki aday ilk 10'un son yerlerine, ilk 3'e dokunmaz; canlı
doğrulanır), `komsu_ekle` (hakemli ya da derin koşuda öndekilerin komşuları hakem havuzuna).
Varsayılan açık (`kaynak_dizini.acik`); kapalıyken ya da dosya yoksa davranış dizinsizle aynı.
Dizinden gelen aday `dizinden` işaretlidir: sonucun eksikliği dizinden önceki listeye göre
(`kurallar.tablo.eksik_nedenleri`)."""

import functools
from collections.abc import Callable
from typing import Any, NamedTuple

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynaklari as kk
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar.temel import Aday, bos_aday, depo_mu

YUVA, ILK, DOGRULANACAK = 2, 10, 3  # yuva adayı, yuvaların bittiği sıra, canlı bakılan aday
KOMSU_ONDE, KOMSU_BASI = 2, 3  # komşusu alınan öndeki aday, aday başına komşu


class Hazir(NamedTuple):
    """Yuvanın ürün listesine dokunmadan hazırlanan kısmı: seçilen adaylar, doğrulama notları,
    GitHub'da bulunamayanlar; dizin okunamadıysa `hata`."""

    secilen: list[Aday]
    notlar: dict[str, str]
    yok: list[str]
    hata: str = ""


def dogrula(adaylar: list[Aday], notlar: dict[str, str]) -> tuple[list[Aday], list[str]]:
    """Dizin adayının sorgu anında canlı doğrulaması, ürünün kuralıyla (`zengin.zenginlestir`;
    notlar `notlar`a): GitHub'da 404 dönen düşer ve döner, arşivli kalır ve kalite notu alır;
    GitHub dışı ya da okunamayan adayın kaynağında "doğrulanmadı"."""
    sozluk = {a["ad"].lower(): a for a in adaylar}
    yok = zg.zenginlestir(sozluk, notlar)
    for a in sozluk.values():
        if not isinstance(a["yildiz"], int):
            a["kaynak"].append("doğrulanmadı")
    return list(sozluk.values()), yok


def hazirla(adlar: set[str], sorgu: str) -> Hazir:
    """Dizinin listede (`adlar`, küçük harf) olmayan ilk `DOGRULANACAK` adayı doğrulanır, ilk
    `YUVA`'sı seçilir."""
    try:
        yeni = [
            a | {"dizinden": True} for a in kd.aday_listesi(sorgu) if a["ad"].lower() not in adlar
        ]
    except Uygulanamaz as hata:
        return Hazir([], {}, [], str(hata)[:120])
    notlar: dict[str, str] = {}
    secilen, yok = dogrula(yeni[:DOGRULANACAK], notlar)
    return Hazir(secilen[:YUVA], notlar, yok)


def yuvala(sonuc: dict[str, Any], sorgu: str, yaninda: Callable[[], object] | None = None) -> None:
    """Yuva kipi: dizinin listede olmayan ilk `YUVA` doğrulanmış adayı ilk `ILK`'in son yerlerine
    (liste kısaysa sonuna); öndeki sıra ve ilk 3 değişmez. Her adaya "N listede". Dizin sorgusu ve
    doğrulaması `yaninda` (ürünün öteki zenginleştirmesi) ile eşzamanlı koşar. Kapalıyken
    (`acik`) yalnız `yaninda`; dosya bozuksa `uygulanamaz` notu, sonuç tam."""
    if not kd.acik():
        if yaninda:
            yaninda()
        return
    adlar = {a["ad"].lower() for a in sonuc["adaylar"]}
    hazir, yan = kk.eszamanli([functools.partial(hazirla, adlar, sorgu), yaninda or _bos])
    yan.result()
    _yerlestir(sonuc, hazir.result())


def _bos() -> None:
    """Yanında iş yok."""


def _yerlestir(sonuc: dict[str, Any], hazir: Hazir) -> None:
    sonuc["taranamadi"].update(hazir.notlar)
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *hazir.yok})
    hata = hazir.hata
    if not hata:
        yer = min(len(sonuc["adaylar"]), ILK - len(hazir.secilen))
        sonuc["adaylar"][yer:yer] = hazir.secilen
        try:
            kd.liste_sayilari(sonuc["adaylar"])
        except Uygulanamaz as e:
            hata = str(e)[:120]
    if hata:
        sonuc.setdefault("uygulanamaz", {})["kaynak-dizini"] = hata
    else:
        sonuc["bakilan_kaynaklar"].append("kaynak-dizini")


def komsu_ekle(sonuc: dict[str, Any]) -> None:
    """Hakemli ya da derin koşu: öndeki ilk `KOMSU_ONDE` adayın dizindeki en çok `KOMSU_BASI`
    GitHub komşusu (listede olmayan, GitHub'da doğrulanan) listenin sonuna ve hakem havuzuna
    (`dizin_komsu`: hakem bu adları da yargılar). Kapalıyken ya da dosya bozuksa hiçbir şey."""
    if not kd.acik():
        return
    var, eklenen = {a["ad"].lower() for a in sonuc["adaylar"]}, []
    try:
        for onde in sonuc["adaylar"][:KOMSU_ONDE]:
            kimlik = onde["ad"] if depo_mu(onde["ad"]) else onde["link"]
            depolar = [k["depo"] for k in kd.komsular(kimlik) if k["depo"] and k["depo"] not in var]
            for depo in depolar[:KOMSU_BASI]:
                var.add(depo)
                eklenen.append(bos_aday(depo, f"https://github.com/{depo}")
                               | {"kaynak": [f"dizin komşusu: {onde['ad']}"[:90]],
                                  "dizinden": True})  # fmt: skip
    except Uygulanamaz:
        return
    adaylar, yok = dogrula(eklenen, sonuc["taranamadi"])
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *yok})
    dogrulanan = [a for a in adaylar if isinstance(a["yildiz"], int)]
    sonuc["adaylar"] += dogrulanan
    sonuc["dizin_komsu"] = [a["ad"] for a in dogrulanan]


def ekle(
    sonuc: dict[str, Any], sorgu: str, komsu: bool, yaninda: Callable[[], object] | None = None
) -> None:
    """Ürün kapısı (`once_var_mi.tara`): yuva (`yuvala`; `yaninda` ile eşzamanlı); hakemli ya da
    derin koşuda (`komsu`) öndekilerin komşuları (`komsu_ekle`)."""
    yuvala(sonuc, sorgu, yaninda)
    if komsu:
        komsu_ekle(sonuc)
