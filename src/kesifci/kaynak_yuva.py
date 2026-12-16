"""Kaynak dizininin (`kaynak_dizini`) ürüne katılması (I-408; `once_var_mi.tara` çağırır):
`yuvala` (listede olmayan ilk iki aday ilk 10'un son yerlerine, ilk 3'e dokunmaz; canlı
doğrulanır), `komsu_ekle` (hakemli ya da derin koşuda öndekilerin komşuları hakem havuzuna).
Varsayılan açık (`kaynak_dizini.acik`); kapalıyken ya da dosya yoksa davranış dizinsizle aynı.
Dizinden gelen aday `dizinden` işaretlidir: sonucun eksikliği dizinden önceki listeye göre
(`kurallar.tablo.eksik_nedenleri`)."""

import functools
from collections.abc import Callable
from typing import Any, NamedTuple, cast

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynaklari as kk
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kaynak_okur import guvenli_adres
from omurga.kesif.kurallar.temel import Aday, bos_aday, depo_mu

YUVA, ILK, DOGRULANACAK = 2, 10, 3  # yuva adayı, yuvaların bittiği sıra, canlı bakılan aday
GORULMEYEN = 3  # tablonun altındaki "doğrulanmadı" satırında en çok
KOMSU_ONDE, KOMSU_BASI = 2, 3  # komşusu alınan öndeki aday, aday başına komşu


class Hazir(NamedTuple):
    """Yuvanın ürün listesine dokunmadan hazırlanan kısmı: seçilen (doğrulanmış) adaylar,
    doğrulanamayanlar (`{ad, link}`), doğrulama notları, GitHub'da bulunamayanlar; dizin
    okunamadıysa `hata`."""

    secilen: list[Aday]
    dogrulanmadi: list[dict[str, str]]
    notlar: dict[str, str]
    yok: list[str]
    hata: str = ""


Dogrulama = tuple[list[Aday], list[Aday], list[str]]  # doğrulanan, okunamayan, 404 dönen


def dogrula(adaylar: list[Aday], notlar: dict[str, str]) -> Dogrulama:
    """Dizin adayının sorgu anında canlı doğrulaması, ürünün kuralıyla (`zengin.zenginlestir`;
    notlar `notlar`a): (doğrulanan, okunamayan, GitHub'da 404 dönen). Doğrulananın adı ve
    bağlantısı GitHub'ın döndürdüğüdür; arşivli kalır ve kalite notu alır."""
    sozluk = {a["ad"].lower(): a for a in adaylar}
    yok = zg.zenginlestir(sozluk, notlar)
    dogrulanan = [a for a in sozluk.values() if isinstance(a["yildiz"], int)]
    return dogrulanan, [a for a in sozluk.values() if a not in dogrulanan], yok


def hazirla(adlar: set[str], sorgu: str) -> Hazir:
    """Dizinin listede (`adlar`, küçük harf) olmayan GitHub adaylarından yuvaya girecek kadarı
    (önce `YUVA`, düşen olursa en çok `DOGRULANACAK`'a dek) doğrulanır. Yuvaya yalnız doğrulanan
    girer; bakılan pencerede doğrulanamayan (ağ, kota) ve GitHub dışı aday "doğrulanmadı" olur."""
    try:
        yeni = [
            a | {"dizinden": True} for a in kd.aday_listesi(sorgu) if a["ad"].lower() not in adlar
        ]
    except Uygulanamaz as hata:
        return Hazir([], [], {}, [], str(hata)[:120])
    github, notlar = [a for a in yeni if depo_mu(a["ad"])][:DOGRULANACAK], {}
    secilen, olmayan, yok = dogrula(github[:YUVA], notlar)
    if len(secilen) < YUVA and github[YUVA:]:  # düşen ya da okunamayan oldu: sıradakiler
        ek = dogrula(github[YUVA:], notlar)
        secilen, olmayan, yok = secilen + ek[0], olmayan + ek[1], yok + ek[2]
    son = max((yeni.index(a) for a in [*secilen, *olmayan]), default=len(yeni) - 1)
    bakilan = [a for a in yeni[: son + 1] if a in olmayan or not depo_mu(a["ad"])]
    return Hazir(secilen[:YUVA], _gorunen(bakilan), notlar, yok)


def _gorunen(adaylar: list[Aday]) -> list[dict[str, str]]:
    """Doğrulanmayan adayın görünen hâli: GitHub deposu bağlantısız (bağlantı yalnız doğrulamanın
    döndürdüğü adres), GitHub dışı aday yalnız güvenli `https` bağlantısıyla (`guvenli_adres`); en
    çok `GORULMEYEN`."""
    gorunen = []
    for a in adaylar:
        if depo_mu(a["ad"]):
            gorunen.append({"ad": a["ad"], "link": ""})
        elif guvenli_adres(a["link"]):
            gorunen.append({"ad": a["ad"], "link": a["link"]})
    return gorunen[:GORULMEYEN]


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
    _yerlestir(sonuc, cast("Hazir", hazir.result()))  # iki işin ortak tipi `object`


def _bos() -> None:
    """Yanında iş yok."""


def _yerlestir(sonuc: dict[str, Any], hazir: Hazir) -> None:
    sonuc["taranamadi"].update(hazir.notlar)
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *hazir.yok})
    if hazir.dogrulanmadi:
        sonuc["dizin_dogrulanmadi"] = hazir.dogrulanmadi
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
    dogrulanan, _, yok = dogrula(eklenen, sonuc["taranamadi"])
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *yok})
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
