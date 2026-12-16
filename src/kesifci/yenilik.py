"""`omurga yenilik [--gun 7] [--json] [--cikis <dosya>]`: haftalık "yeni ne çıktı" taraması
(I-394, kesif.md §3 iş 2.4 ve 2.2). Beslemeler (`yenilik_kaynak`) eşzamanlı okunur, depolar
birleşir (kaç bağımsız kaynakta), canlı ölçüler GraphQL'le toplu (`toplu.sorgu`; `PARCA` depo bir
istek, REST çekirdek hakkı yenmez), çöp elenir (nedeni sayılır, `yenilik_suz`), daha önce
gösterilen atlanır (kullanıcı önbelleğinde görülen kaydı; bozuksa yok sayılır). İki çıktı:
projenin `[[yazilan]]` saklı sorgularıyla eşleşen yeni depolar ("hazırı çıkmış olabilir") ve genel
en iyi `ILK`. Modele sormaz; `--json` ajanlar için. Çıkış: 0 tam, 3 eksik (kaynak ya da ölçü
düştü), 1 hiçbir kaynak okunmadı."""

import argparse
import functools
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from omurga.kesif import kaynaklari as kk
from omurga.kesif import onbellek, toplu
from omurga.kesif import paketler as kp
from omurga.kesif import yenilik_kaynak as yk
from omurga.kesif import yenilik_suz as ys
from omurga.kesif._dis import Taranamadi, ag, json_oku, kaynaklar
from omurga.kesif.kurallar.tablo import adres_hucresi, serbest
from omurga.kesif.kurallar.temel import Aday, temiz_veri, temizle

ILK, GORULEN_GUN, DISARIDA_AZAMI = 15, 365, 6
PARCA = 20  # depo: bir GraphQL isteği (50'lik istek GitHub'da 502 verdi, 16.12)
KAYNAKLAR = {
    "trending": yk.trend, "show-hn": yk.hn, "console.dev": yk.console,
    "selfh.st": yk.selfhst, "this-week-in-rust": yk.twir, "taze-katalog": yk.taze,
}  # fmt: skip


def gorulen_yolu() -> Path:
    """Gösterilenler kaydı (kullanıcı önbelleği): `sahip/ad` (küçük harf) → ilk gösterim günü."""
    return kp.onbellek_dizini() / "yenilik" / "gorulen.json"


def gorulen_oku() -> tuple[dict[str, str], str]:
    """Kayıt ve not; dosya yoksa boş, bozuksa yok sayılır (not)."""
    if (kayit := onbellek.oku(gorulen_yolu(), None)) is None:
        return {}, ""
    try:
        veri = json_oku(kayit[0])["gorulen"]
        return {str(k): str(v)[:10] for k, v in veri.items()}, ""
    except (Taranamadi, KeyError, TypeError, AttributeError):
        return {}, "görülen kaydı bozuk, yok sayıldı"


def _oku(gun: int, simdi: datetime) -> dict[str, yk.Okunan | str]:
    """Kaynaklar eşzamanlı; düşen kaynağın yerinde hata metni."""
    isler = [functools.partial(f, gun, simdi) for f in KAYNAKLAR.values()]
    sonuc: dict[str, yk.Okunan | str] = {}
    for ad, gelecek in zip(KAYNAKLAR, kk.eszamanli(isler), strict=True):
        try:
            sonuc[ad] = gelecek.result()
        except kk.HATA as hata:
            sonuc[ad] = temizle(kk.neden(hata))[:120]
    return sonuc


def olc(adlar: list[str]) -> dict[str, dict | None]:
    """GraphQL düğümleri (`toplu.sorgu`, `ys.GOVDE`): istenen ad (küçük harf) → düğüm ya da None
    (GitHub'da yok); istek düştüyse ad hiç yer almaz (ölçülemedi)."""
    olcu: dict[str, dict | None] = {}
    for i in range(0, len(adlar), PARCA) if ag.kurulu() else ():
        parca = adlar[i : i + PARCA]
        veri = toplu._graphql(toplu.sorgu(parca, ys.GOVDE))  # toplu okumanın tek kapısı
        olcu |= {ad.lower(): veri[f"r{j}"] for j, ad in enumerate(parca) if f"r{j}" in veri}
    return olcu


def _adaylar(okunan: dict[str, yk.Okunan | str], bugun: date) -> tuple[list[Aday], Counter, int]:
    """Ölçülen, birleşen (yeni adıyla) ve elenmeyen adaylar; eleme nedeni sayımı (kaynak başına da
    `kaynak:neden`), ölçülemeyen depo sayısı."""
    kaynak: dict[str, dict[str, Any]] = {}
    for ad, o in okunan.items():
        for d in o.depolar if isinstance(o, yk.Okunan) else []:
            kaynak.setdefault(d.lower(), {"ad": d, "kaynak": set()})["kaynak"].add(ad)
    olcu, birlesik, elenen = olc([k["ad"] for k in kaynak.values()]), {}, Counter()
    for anahtar, k in kaynak.items():
        try:
            a = ys.aday(dugum) if (dugum := olcu.get(anahtar)) else None
        except (ValueError, *kk.HATA):
            a = None
        if anahtar in olcu and a is None:
            elenen.update(["GitHub'da yok", *(f"{s}:GitHub'da yok" for s in k["kaynak"])])
        if a is not None:
            var = birlesik.setdefault(a["ad"].lower(), a | {"kaynak": set()})
            var["kaynak"] |= k["kaynak"]
    kalan = []
    for a in birlesik.values():
        if neden := ys.neden(a, bugun):
            elenen.update([neden, *(f"{s}:{neden}" for s in a["kaynak"])])
        else:
            kalan.append(a | {"kaynak": sorted(a["kaynak"])})
    return kalan, elenen, sum(k not in olcu for k in kaynak)


def tara(gun: int, simdi: datetime) -> dict[str, Any]:
    """Tam koşu: sonuç sözlüğü (JSON'a hazır); gösterilenler görülen kaydına yazılır."""
    bugun, okunan = simdi.date(), _oku(gun, simdi)
    kalan, elenen, olculemedi = _adaylar(okunan, bugun)
    gorulen, not_ = gorulen_oku()
    sinir = (bugun - timedelta(days=GORULEN_GUN)).isoformat()  # daha eskisi unutulur
    gorulen = {k: v for k, v in gorulen.items() if v >= sinir}
    yeni = [a for a in kalan if a["ad"].lower() not in gorulen]
    yazilan = kaynaklar.yukle().get("yazilan", [])
    ilgi = ys.ilgilendiren(yeni, yazilan, kk.sozluk())
    en_iyi = ys.sirala(yeni, bugun)[:ILK]
    gosterilen = {a["ad"].lower() for a in en_iyi} | {i["ad"].lower() for i in ilgi}
    gorulen |= dict.fromkeys(gosterilen, bugun.isoformat())
    yazma = onbellek.yaz(gorulen_yolu(), json.dumps({"gorulen": gorulen}, sort_keys=True))
    return {
        "tarih": bugun.isoformat(), "gun": gun, "kaynaklar": _kaynak_ozeti(okunan, elenen),
        "elenen": {k: v for k, v in elenen.items() if ":" not in k}, "olculemedi": olculemedi,
        "daha_once_gosterilen": len(kalan) - len(yeni), "ilgilendiren": ilgi, "en_iyi": en_iyi,
        "github_disi": [d for o in okunan.values() if isinstance(o, yk.Okunan) for d in o.disarida],
        "notlar": [n for n in (not_, yazma) if n],
    }  # fmt: skip


def _kaynak_ozeti(okunan: dict[str, yk.Okunan | str], elenen: Counter) -> dict[str, dict]:
    ozet = {}
    for ad, o in okunan.items():
        if isinstance(o, str):
            ozet[ad] = {"girdi": 0, "depo": 0, "elenen": 0, "dustu": True, "not": o}
            continue
        sayi = sum(v for k, v in elenen.items() if k.startswith(f"{ad}:"))
        disi = f"GitHub dışı {len(o.disarida)}" if o.disarida else ""
        ozet[ad] = {"girdi": o.girdi, "depo": len(o.depolar), "elenen": sayi, "dustu": False,
                    "not": "; ".join(n for n in (o.not_, disi) if n)}  # fmt: skip
    return ozet


def _baglanti(ad: str, link: str) -> str:
    return f"[{serbest(ad)}]({adres_hucresi(link)})" if link else serbest(ad)


def _satir(n: int, a: Aday) -> str:
    hucreler = [str(n), _baglanti(a["ad"], a["link"]), serbest(a["aciklama"][:90]),
                ", ".join(a["kaynak"]), str(a["yildiz"]), a["son_itme"],
                serbest(a["lisans"])]  # fmt: skip
    return f"| {' | '.join(hucreler)} |"


def markdown(s: dict[str, Any]) -> str:
    """Tek ekranlık rapor: kaynak tablosu, elenenler, bizi ilgilendirenler, en iyi `ILK`."""
    satir = [f"# Yeni ne çıktı · {s['tarih']} (son {s['gun']} gün)", "",
             "| kaynak | girdi | depo | elenen | not |", "|---|---|---|---|---|"]  # fmt: skip
    satir += [f"| {k} | {o['girdi']} | {o['depo']} | {o['elenen']} | "
              f"{'düştü: ' * o['dustu']}{serbest(o['not'])} |"
              for k, o in s["kaynaklar"].items()]  # fmt: skip
    elenen = " · ".join(f"{k} {v}" for k, v in sorted(s["elenen"].items(), key=lambda x: -x[1]))
    satir += ["", f"Elenen: {elenen or 'yok'}; ölçülemedi {s['olculemedi']}; daha önce "
              f"gösterilen {s['daha_once_gosterilen']}", "", "## Bizi ilgilendirenler"]  # fmt: skip
    satir += [
        f"- {_baglanti(i['ad'], i['link'])}: {serbest(i['yazilan'])} için "
        f'("{serbest(i["sorgu"])}"); bunu biz yazmıştık, hazırı çıkmış olabilir'
        for i in s["ilgilendiren"]
    ] or ["- yok"]
    satir += ["", f"## En iyi {ILK}", "| # | depo | ne | kaynak | yıldız | itme | lisans |",
              "|---|---|---|---|---|---|---|"]  # fmt: skip
    satir += [_satir(n, a) for n, a in enumerate(s["en_iyi"], 1)]
    disarida = [_baglanti(d["ad"], d["link"]) for d in s["github_disi"][:DISARIDA_AZAMI]]
    satir += [f"\nGitHub dışı (ölçülmedi): {' · '.join(disarida)}"] if disarida else []
    return "\n".join(satir + [f"\nNot: {serbest(n)}" for n in s["notlar"]]) + "\n"


def main(argv: list[str] | None = None) -> None:
    """Komut satırı; çıktı stdout'a ya da `--cikis` dosyasına."""
    ayr = argparse.ArgumentParser(prog="omurga yenilik", description="Haftalık yeni araç taraması.")
    ayr.add_argument("--gun", type=int, default=7, choices=range(1, 31), metavar="1-30",
                     help="pencere: son kaç gün (varsayılan 7)")  # fmt: skip
    ayr.add_argument("--json", action="store_true", help="ajanlar için JSON")
    ayr.add_argument("--cikis", type=Path, help="çıktıyı bu dosyaya yaz")
    arg = ayr.parse_args(argv)
    sonuc = temiz_veri(tara(arg.gun, datetime.now(UTC)))
    metin = json.dumps(sonuc, ensure_ascii=False, indent=1) if arg.json else markdown(sonuc)
    if arg.cikis:
        arg.cikis.write_text(metin, encoding="utf-8")
    else:
        sys.stdout.write(metin)
    dusen = [o for o in sonuc["kaynaklar"].values() if o["dustu"]]
    if len(dusen) == len(KAYNAKLAR):
        sys.exit(1)
    if dusen or sonuc["olculemedi"]:
        sys.exit(3)
