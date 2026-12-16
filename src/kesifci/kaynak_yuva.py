"""Kaynak dizininin (`kaynak_dizini`) ürüne katılması (I-408; `once_var_mi.tara` çağırır):
`yuvala` (listede olmayan ilk iki aday ilk 10'un son yerlerine, ilk 3'e dokunmaz; canlı
doğrulanır), `komsu_ekle` (hakemli ya da derin koşuda öndekilerin komşuları hakem havuzuna).
Varsayılan açık (`kaynak_dizini.acik`); kapalıyken ya da dosya yoksa davranış dizinsizle aynı."""

from typing import Any

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import zengin as zg
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar.temel import Aday, bos_aday, depo_mu

YUVA, ILK, DOGRULANACAK = 2, 10, 6  # yuva adayı, yuvaların bittiği sıra, canlı bakılan aday
KOMSU_ONDE, KOMSU_BASI = 2, 3  # komşusu alınan öndeki aday, aday başına komşu


def dogrula(adaylar: list[Aday], sonuc: dict[str, Any]) -> list[Aday]:
    """Dizin adayının sorgu anında canlı doğrulaması, ürünün kuralıyla (`zengin.zenginlestir`):
    GitHub'da 404 dönen düşer (`bulunamayan`), arşivli kalır ve kalite notu alır; GitHub dışı ya da
    okunamayan adayın kaynağında "doğrulanmadı"."""
    sozluk = {a["ad"].lower(): a for a in adaylar}
    yok = zg.zenginlestir(sozluk, sonuc["taranamadi"])
    sonuc["bulunamayan"] = sorted({*sonuc.get("bulunamayan", []), *yok})
    for a in sozluk.values():
        if not isinstance(a["yildiz"], int):
            a["kaynak"].append("doğrulanmadı")
    return list(sozluk.values())


def yuvala(sonuc: dict[str, Any], sorgu: str) -> None:
    """Yuva kipi: dizinin listede olmayan ilk `YUVA` doğrulanmış adayı ilk `ILK`'in son yerlerine
    (liste kısaysa sonuna); öndeki sıra ve ilk 3 değişmez. Her adaya "N listede". Kapalıyken
    (`acik`) hiçbir şey yapmaz; dosya bozuksa `uygulanamaz` notu, sonuç tam."""
    if not kd.acik():
        return
    try:
        var = {a["ad"].lower() for a in sonuc["adaylar"]}
        yeni = [a for a in kd.aday_listesi(sorgu) if a["ad"].lower() not in var][:DOGRULANACAK]
        secilen = dogrula(yeni, sonuc)[:YUVA]
        yer = min(len(sonuc["adaylar"]), ILK - len(secilen))
        sonuc["adaylar"][yer:yer] = secilen
        kd.liste_sayilari(sonuc["adaylar"])
    except Uygulanamaz as hata:
        sonuc.setdefault("uygulanamaz", {})["kaynak-dizini"] = str(hata)[:120]
        return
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
                               | {"kaynak": [f"dizin komşusu: {onde['ad']}"[:90]]})  # fmt: skip
    except Uygulanamaz:
        return
    dogrulanan = [a for a in dogrula(eklenen, sonuc) if isinstance(a["yildiz"], int)]
    sonuc["adaylar"] += dogrulanan
    sonuc["dizin_komsu"] = [a["ad"] for a in dogrulanan]


def ekle(sonuc: dict[str, Any], sorgu: str, komsu: bool) -> None:
    """Ürün kapısı (`once_var_mi.tara`): yuva (`yuvala`); hakemli ya da derin koşuda (`komsu`)
    öndekilerin komşuları (`komsu_ekle`)."""
    yuvala(sonuc, sorgu)
    if komsu:
        komsu_ekle(sonuc)
