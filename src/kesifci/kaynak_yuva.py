"""Ek kanalların ürüne katılması (I-408, I-409; tek kapı `ekle`, `once_var_mi.tara` çağırır): tek
yuva kuralının (`kucuk.KOTA`: taze katalog 1, kaynak dizini 2) adayları ilk 10'un son yerlerine,
ilk 3'e dokunmadan. Yuvaya yalnız canlı DOĞRULANAN aday girer (ürünün kuralıyla, `zengin`: 404
düşer; arşivli ve bayat notu `kayit.isaretle`'de; doğrulamanın döndürdüğü yeni adla yeniden
ayıklanır) ya da listede zaten aşağıda olan satır yukarı taşınır. Sorgu başına en çok
`DOGRULANACAK` canlı okuma, tur içinde eşzamanlı; bakılıp doğrulanamayan (ağ, kota) ve GitHub
dışı aday tablonun altında ayrı satırdadır. Kanal adayı `ek_kanal` işaretlidir: sonucun eksikliği
ek kanallardan önceki listeye göre (`kurallar.tablo.eksik_nedenleri`). Hakemli ya da derin koşuda
kanal adayları (`kucuk.havuza`) ve dizin komşuları (`komsu_ekle`) hakem havuzuna; derin koşuda
gömme kanalı da. Dizin kapalı (`kaynak_dizini.acik`), kanal dosyaları ya da gömme paketi yoksa
sonuç ek kanalsızla aynı."""

import contextlib
import functools
from collections.abc import Callable
from typing import Any, Literal, NamedTuple, cast

from kesifci import katalog as kc
from kesifci import kaynak_dizini as kd
from kesifci import kaynak_okur as ko
from kesifci import kaynaklari as kk
from kesifci import kucuk
from kesifci import zengin as zg
from kesifci._dis import Uygulanamaz
from kesifci.kurallar.temel import Aday, bos_aday, depo_mu

DOGRULANACAK = 4  # sorgu başına yuva adayına canlı okuma (komşular ayrı: yalnız hakem havuzunda)
GORULMEYEN = 3  # tablonun altındaki "doğrulanmadı" satırında en çok
KOMSU_ONDE, KOMSU_BASI = 2, 3  # komşusu alınan öndeki aday, aday başına komşu
Kip = Literal["", "havuz", "derin"]  # havuz: hakemli koşu; derin: havuz ve gömme kanalı


class Hazir(NamedTuple):
    """Ürün listesine dokunmadan hazırlanan kısım: havuz için kanal listeleri (doğrulanan yeni
    adıyla, düşen yok), yuvaya girecekler, doğrulanamayanlar (`{ad, link}`), doğrulama notları,
    GitHub'da bulunamayanlar, yeniden adlandırmalar (yeni ad → eski adlar), kanal notları."""

    listeler: dict[str, list[Aday]]
    secilen: list[Aday]
    dogrulanmadi: list[dict[str, str]]
    notlar: dict[str, str]
    yok: list[str]
    takma: dict[str, set[str]]
    uygulanamaz: dict[str, str]


def kimlik(a: Aday) -> str:
    """Yinelemede adayın kimliği: GitHub deposuysa küçük harfli ad, değilse adresinin anahtarı."""
    return a["ad"].lower() if depo_mu(a["ad"]) else ko.anahtar(a["link"])


class Dogrulama:
    """Bir sorgunun canlı doğrulaması (en çok `azami` okuma): bakılan eski ad (küçük harf) →
    doğrulanan aday (GitHub'ın döndürdüğü ad ve bağlantı; taşınmışsa `eski_ad`) ya da None (404,
    okunamadı ya da bütçe bitti)."""

    def __init__(self, azami: int = DOGRULANACAK) -> None:
        self.azami = azami
        self.sonuc: dict[str, Aday | None] = {}
        self.okunamayan: set[str] = set()
        self.notlar: dict[str, str] = {}
        self.yok: list[str] = []
        self.takma: dict[str, set[str]] = {}

    def tur(self, adaylar: list[Aday]) -> None:
        """Bütçe içindekiler eşzamanlı okunur (`zengin.zenginlestir`), aşan bakılmadan düşer."""
        kalan = max(0, self.azami - len(self.sonuc))
        bakilan = {a["ad"].lower(): a for a in adaylar[:kalan]}
        sozluk = {eski: a | {"yildiz": "?"} for eski, a in bakilan.items()}
        self.sonuc |= dict.fromkeys((a["ad"].lower() for a in adaylar), None)
        self.yok += zg.zenginlestir(sozluk, self.notlar)
        for eski, a in sozluk.items():
            if not isinstance(a["yildiz"], int):
                self.okunamayan.add(eski)
                continue
            a.pop("katalog", None)  # canlı ölçü geldi: katalogdaki bayat değer gerekmez
            if a["aciklama"] == "?":  # GitHub'da açıklama yok: kanalınki kalır
                a["aciklama"] = bakilan[eski].get("aciklama", "?")
            if a["ad"].lower() != eski:
                a["eski_ad"] = eski
                self.takma.setdefault(a["ad"].lower(), set()).add(eski)
            self.sonuc[eski] = a

    def dogru(self) -> set[str]:
        """Doğrulanan adayların (yeni) adları."""
        return {a["ad"].lower() for a in self.sonuc.values() if a}

    def uygula(self, liste: list[Aday], yuva: bool, listede: set[str]) -> list[Aday]:
        """Kanal listesi doğrulamadan sonra: bakılan aday doğrulanmış hâliyle ya da düşmüş, aynı
        ad bir kez. `yuva`: GitHub dışı aday (listede değilse) de düşer: doğrulanamaz."""
        cikti, adlar = [], set()
        for a in liste:
            bakilan = a["ad"].lower() in self.sonuc
            yeni = self.sonuc[a["ad"].lower()] if bakilan else a
            uzak = yuva and not depo_mu(a["ad"]) and a["ad"].lower() not in listede
            if yeni and not uzak and yeni["ad"].lower() not in adlar:
                adlar.add(yeni["ad"].lower())
                cikti.append(yeni)
        return cikti


def _sec(ust: set[str], listede: set[str], listeler: dict[str, list[Aday]], d: Dogrulama) -> list:
    """Tek yuva kuralının seçimi (`kucuk.sec`) yalnız doğrulanmış ya da listede olan adayla:
    seçimde bakılmamış aday kalmayana dek tur tur doğrulanır."""
    while True:
        uygun = {k: d.uygula(v, True, listede) for k, v in listeler.items()}
        secim = kucuk.sec(ust, uygun, kucuk.KOTA)
        tamam = listede | d.dogru()
        bakilacak = [a["ad"].lower() for a in secim if a["ad"].lower() not in tamam]
        if not bakilacak:
            return secim
        kanaldan = {a["ad"].lower(): a for v in uygun.values() for a in v}  # seçim etiketi yok
        d.tur([kanaldan[ad] for ad in bakilacak])


def hazirla(sorgu: str, adaylar: list[Aday], derin: bool = False) -> Hazir:
    """Kanallar (`kucuk.kanallar`), yuva seçimi ve doğrulaması; `adaylar` ürünün listesi (okunur).
    Havuz listelerinde doğrulanmayan katalog adayına katalogdaki bayat ölçü (ağsız)."""
    uygulanamaz: dict[str, str] = {}
    listeler = {
        k: [a | {"ek_kanal": True} for a in v]
        for k, v in kucuk.kanallar(sorgu, uygulanamaz, derin).items()
    }
    listede, d = {a["ad"].lower() for a in adaylar}, Dogrulama()
    secilen = _sec({a["ad"].lower() for a in adaylar[: kucuk.ILK]}, listede, listeler, d)
    gorunen = _gorunen(listeler, d, {kimlik(a) for a in adaylar})
    havuz = {k: d.uygula(v, False, listede) for k, v in listeler.items()}
    for v in havuz.values():
        kc.katalogdan_doldur({a["ad"].lower(): a for a in v}, ())
    return Hazir(havuz, secilen, gorunen, d.notlar, d.yok, d.takma, uygulanamaz)


def _gorunen(
    listeler: dict[str, list[Aday]], d: Dogrulama, kimlikler: set[str]
) -> list[dict[str, str]]:
    """Her kanalda son bakılan adaya dek doğrulanamayan GitHub deposu (bağlantısız: bağlantı
    yalnız doğrulamanın döndürdüğü adres) ve listede olmayan GitHub dışı aday (yalnız güvenli
    `https` bağlantısıyla, `guvenli_adres`); en çok `GORULMEYEN`."""
    gorunen: dict[str, dict[str, str]] = {}
    for liste in listeler.values():
        bakilan = [i for i, a in enumerate(liste) if a["ad"].lower() in d.sonuc]
        for a in liste[: bakilan[-1] + 1] if bakilan else []:
            if a["ad"].lower() in d.okunamayan:
                gorunen.setdefault(a["ad"].lower(), {"ad": a["ad"], "link": ""})
            elif _disarida(a, kimlikler):
                gorunen.setdefault(kimlik(a), {"ad": a["ad"], "link": a["link"]})
    return list(gorunen.values())[:GORULMEYEN]


def _disarida(a: Aday, kimlikler: set[str]) -> bool:
    """Listede olmayan GitHub dışı aday, güvenli `https` bağlantısıyla."""
    return not depo_mu(a["ad"]) and kimlik(a) not in kimlikler and ko.guvenli_adres(a["link"])


def ekle(
    sonuc: dict[str, Any], sorgu: str, kip: Kip = "", yaninda: Callable[[], object] | None = None
) -> None:
    """Ürün kapısı: yuvalar (hazırlık `yaninda` ile, ürünün öteki zenginleştirmesiyle eşzamanlı;
    onun hatası çağırana gider); `kip` havuz ya da derinse kanal adayları ve dizin komşuları hakem
    havuzuna, derinse gömme kanalı da."""
    hazir_, yan = kk.eszamanli(
        [functools.partial(hazirla, sorgu, list(sonuc["adaylar"]), kip == "derin"), yaninda or _bos]
    )
    yan.result()
    hazir = cast("Hazir", hazir_.result())  # iki işin ortak tipi `object`
    _yerlestir(sonuc, hazir)
    if kip:
        kucuk.havuza(sonuc, hazir.listeler)
        komsu_ekle(sonuc)


def _bos() -> None:
    """Yanında iş yok."""


def _yerlestir(sonuc: dict[str, Any], hazir: Hazir) -> None:
    """Seçilenler listeye (`kucuk.yerlestir`), notlar sonuca; dizin okunduysa her adaya "N
    listede"."""
    sonuc["taranamadi"].update(hazir.notlar)
    if hazir.yok:
        sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *hazir.yok})
    if hazir.dogrulanmadi:
        sonuc["dogrulanmadi"] = hazir.dogrulanmadi
    uygulanamaz = dict(hazir.uygulanamaz)
    sonuc["adaylar"] = kucuk.yerlestir(sonuc["adaylar"], hazir.secilen)
    if "dizin" in hazir.listeler:
        try:
            kd.liste_sayilari(sonuc["adaylar"], takma=hazir.takma)
            sonuc["bakilan_kaynaklar"].append("kaynak-dizini")
        except Uygulanamaz as e:
            uygulanamaz["kaynak-dizini"] = str(e)[:120]
    if uygulanamaz:
        sonuc.setdefault("uygulanamaz", {}).update(uygulanamaz)


def liste_izi(adaylar: list[Aday]) -> None:
    """Adayın kaç bağımsız awesome listesinde geçtiği (`awesome`; sıra puanı) yerel dizinden:
    `zengin.ekosistem` dolu alan için uzaktaki siteye sormaz (ölçüm 17.12: tek istek 34 sn'ye
    çıkıyordu). Dizin yoksa dokunmaz, site yedek kalır."""
    if not kd.acik():
        return
    with contextlib.suppress(Uygulanamaz):
        kd.liste_sayilari(adaylar)
        for a in adaylar:
            a["awesome"] = a.get("listede", 0)


def komsu_ekle(sonuc: dict[str, Any]) -> None:
    """Hakemli ya da derin koşu: öndeki ilk `KOMSU_ONDE` adayın dizindeki en çok `KOMSU_BASI`
    GitHub komşusu (listede olmayan, GitHub'da doğrulanan; yeni adı listedeyse düşer) listenin
    sonuna ve hakem havuzuna (`dizin_komsu`). Kapalıyken ya da dosya bozuksa hiçbir şey."""
    if not kd.acik():
        return
    var, eklenen = {a["ad"].lower() for a in sonuc["adaylar"]}, []
    try:
        for onde in sonuc["adaylar"][:KOMSU_ONDE]:
            arac = onde["ad"] if depo_mu(onde["ad"]) else onde["link"]
            depolar = [d for d in kd.komsular(arac) if d not in var]
            for depo in depolar[:KOMSU_BASI]:
                var.add(depo)
                eklenen.append(bos_aday(depo, f"https://github.com/{depo}")
                               | {"kaynak": [f"dizin komşusu: {onde['ad']}"[:90]],
                                  "ek_kanal": True})  # fmt: skip
    except Uygulanamaz:
        return
    d = Dogrulama(len(eklenen))
    d.tur(eklenen)
    kimlikler = {kimlik(a) for a in sonuc["adaylar"]}
    dogrulanan = [a for a in d.uygula(eklenen, True, set()) if kimlik(a) not in kimlikler]
    sonuc["taranamadi"].update(d.notlar)
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *d.yok})
    sonuc["adaylar"] += dogrulanan
    sonuc["dizin_komsu"] = [a["ad"] for a in dogrulanan]
