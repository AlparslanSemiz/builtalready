"""`uv run python -m omurga once-var-mi "<sorgu>" | --yazilan <ad> | --olc | --sinav <dosya>
[--kol <ad>] [--json] [--yildizli] [--modelsiz] [--derin] [--amac … --kisit … --haric … --bicim …
--ihtiyac-json <dosya|->]`: yazmadan önce hazır aracı arar (yetenekler §7, I-358, I-360, I-366).
Tarama modelsiz, anahtarsız uçlar (`omurga/kaynaklar.toml`, `kaynaklari.py`, `zengin.py`). Uzun
cümlede model yolu (`model.py`; `--modelsiz` kapatır); çağıranın amacı `amac.py`, web `web.py`;
deney anahtarları (`LONCA_DENEY_*`, `LONCA_WEB`) kapalıyken davranış aynı. Sıralama yalnız yıldız
değildir. Depoya yazmaz, kabuk açmaz; hata veren kaynak "taranamadı" olur, değer uydurulmaz.
Kararı model verir (`.claude/skills/once-var-mi/SKILL.md`). `--olc`, `--sinav`: `sinav`."""

import argparse
import functools
import json
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any, NoReturn

from omurga.kesif import butce, hakem, kayit, kucuk, sinav, web
from omurga.kesif import ihtiyac as ki
from omurga.kesif import katalog as kc
from omurga.kesif import kaynak_yuva as ky
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif import paketler as kp
from omurga.kesif import zengin as zg
from omurga.kesif._dis import (
    BICIM_HATASI,
    Taranamadi,
    Uygulanamaz,
    cocuklari_oldur,
    kaynaklar,
)
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar.siralama import kumeler, sirala
from omurga.kesif.kurallar.temel import REPO_ADI, Aday, ekle, liste_ara, temizle
from omurga.kesif.onbellek import bir_kez, github, kosu

__all__ = ["REPO_ADI", "Taranamadi"]  # sınamalar ve çağıranlar buradan alır
SORGU_AZAMI = 1000  # harf: daha uzun sorgu argparse hatası (kayıt eşleşmesi karesel büyürdü)
KESINTI_CIKIS = 130  # Ctrl-C (128 + SIGINT)
EKSIK_CIKIS = 3  # sonuç eksik: GitHub araması ya da istenen model yolu düşük, ya da aday yok
# `tara` çıktısı: aranan, kayitta, bakilan_kaynaklar, adaylar, ... (JSON'a gider)
Sonuc = dict[str, Any]


def kaynaklari_sec(veri: dict[str, Any], kol: str | None = None) -> list[dict[str, Any]]:
    """Yoklanacaklar (`tarama` alanı olanlar): genel olanlar + `--kol` verilirse onunkiler."""
    secilen = []
    for k in veri["kaynak"]:
        alan = set(_alanlar(k))
        if k.get("tarama") and {"genel", kol} & alan:
            secilen.append(k)
    return secilen


def kaynak_tara(k: dict[str, Any], sorgu: str, taranamadi: dict[str, str]) -> list[Aday]:
    """Tek kaynağın adayları (`tarama` türüne göre); taranamayan varyant notu `taranamadi`'ye."""
    if k["tarama"] == "github-arama":
        adaylar, hatalar = kk.github_ara(sorgu, kc.guclu_ikililer(sorgu))
        if hatalar:
            taranamadi[f"{k['ad']} ({len(hatalar)} varyant)"] = "; ".join(hatalar)[:300]
        return adaylar
    tarayici = {
        "hn": kk.hn_ara,
        "katalog": lambda s: ki.katalog_tara(s, taranamadi),  # + ihtiyaç metni (RRF)
        "yildizli": kk.yildizli_ara,
        "npm": lambda s: kk.paket_ara(s, "npm"),
        "crates": lambda s: kk.paket_ara(s, "crates"),
    }.get(k["tarama"])
    if tarayici:
        return tarayici(sorgu)
    if k["tarama"] == "brew":
        adaylar, not_ = kp.brew_ara(kumeler(sorgu, kk.sozluk()))
        if not_:  # anahtarda "/": ölçümde "taranamadı" değil, not (bayat ya da yazılamadı)
            taranamadi[f"{k['ad']}/önbellek"] = not_
        return adaylar
    yol = f"repos/{kaynaklar.repo_adi(k['url'])}/readme"
    return liste_ara(bir_kez(repr(("liste", yol)), lambda: github(yol, ham=True)), sorgu)


def tara(
    sorgu: str, kol: str | None = None, yildizli: bool = False, model: km.Model = True
) -> Sonuc:
    """Önce veri tabanı, sonra dış kaynaklar; uzun cümlede model yolu (`model`: açık, kapalı,
    önceden alınmış öneri ya da `km.Hazir`: çağıranın amacıyla; kapalıysa nedeni yazılır); aranan,
    kayitta, bakılan, taranamadı, adaylar, model. Koşu içinde aynı ağ isteği bir kez gider."""
    veri, on = kaynaklar.yukle(), km.Hazir.kur(model)

    def tek(q: str) -> Sonuc:
        return _tara(veri, q, kol, yildizli)

    with kosu(), butce.kayit() as arama:
        if not on.kapali and (on.girdi is not None or km.cumle_mi(sorgu)):
            sonuc = km.genislet(sorgu, tek, on=on)
        else:
            sonuc = km.amac.modelsiz(sorgu, tek, on.girdi)
            if km.cumle_mi(sorgu):
                sonuc["model"] = "model yolu kullanılamadı: kapalı (--modelsiz)"
        web.ekle(sonuc, sorgu, on.web)  # T7: `LONCA_WEB` ya da `--derin`; kapalıyken boş
        hakemli = not on.kapali and hakem.acik()  # deney T4: düşerse hüküm yok, sonuç tam
        kk.ilerle("deps.dev puanı")
        depsdev = any(k["tarama"] == "depsdev" for k in kaynaklari_sec(veri, kol))
        puan = (sonuc["adaylar"], sonuc["bakilan_kaynaklar"], sonuc["taranamadi"])
        yan = functools.partial(zg.puanla, *puan) if depsdev else None  # I-408: dizinle eşzamanlı
        kip = "derin" if on.derin else "havuz" if hakemli else ""  # ek kanallar, yuvalar (I-409)
        ky.ekle(sonuc, sorgu, kip, yaninda=yan)  # dizin: LONCA_KAYNAK_DIZINI=0 kapatır
        if hakemli:
            hakem.degerlendir(sonuc, derin=on.derin)
        kayit.isaretle(veri, sonuc)
    if butce.butce() is not None or arama["atlanan"]:
        sonuc["arama"] = {"ozet": butce.ozet(arama), **arama}  # sayı ve sorgular (JSON)
    sonuc["eksik_nedenleri"] = kt.eksik_nedenleri(sonuc)
    sonuc["eksik"] = bool(sonuc["eksik_nedenleri"])
    return sonuc


def _kaynaklardan(
    taranan: list[dict[str, Any]], sorgu: str
) -> tuple[dict[str, Aday], list[str], dict[str, str], dict[str, str]]:
    """Kaynaklar eşzamanlı taranır, sonuçları kaynak sırasıyla birleşir (çıktı sıralı koşuyla
    aynı): (adaylar, bakılan, taranamadı, uygulanamaz). Tek kaynağın hatası (beklenmeyen de)
    yalnız o kaynağı düşürür."""
    adaylar, bakilan, taranamadi, uygulanamaz = {}, [], {}, {}
    notlar: list[dict[str, str]] = [{} for _ in taranan]
    sonuclar = kk.eszamanli(
        [functools.partial(kaynak_tara, k, sorgu, n) for k, n in zip(taranan, notlar, strict=True)]
    )
    for k, sonuc, not_ in zip(taranan, sonuclar, notlar, strict=True):
        taranamadi |= not_
        try:
            ekle(adaylar, sonuc.result(), k["ad"])
            bakilan.append(k["ad"])
        except Uygulanamaz as hata:  # kaynak bu sorguyu kabul etmedi: ölçümü bozmaz
            uygulanamaz[k["ad"]] = str(hata)[:120]
        except Taranamadi as hata:
            taranamadi[k["ad"]] = str(hata)
        except BICIM_HATASI as hata:
            taranamadi[k["ad"]] = f"cevap beklenen biçimde değil ({type(hata).__name__})"
        except kk.IC_HATA as hata:
            taranamadi[k["ad"]] = kk.neden(hata)
    return adaylar, bakilan, taranamadi, uygulanamaz


def _tara(veri: dict[str, Any], sorgu: str, kol: str | None, yildizli: bool) -> Sonuc:
    """Tek sorgunun modelsiz taraması (kalite notu, "bizde" ve deps.dev puanı `tara`da)."""
    kk.ilerle(f"taranıyor: {sorgu[:60]}")
    secilen = kaynaklari_sec(veri, kol)
    ekler = [{"ad": "yıldızlı", "tarama": "yildizli"}] if yildizli else []
    taranan = [k for k in secilen if k["tarama"] not in ("depsdev", "ecosystems")] + ekler
    adaylar, bakilan, taranamadi, uygulanamaz = _kaynaklardan(taranan, sorgu)
    yok = zg.zenginlestir(adaylar, taranamadi)
    kc.katalogdan_doldur(adaylar, yok)
    terim, bugun = kumeler(sorgu, kk.sozluk()), datetime.now(UTC).date()
    hafif = butce.hafif(sorgu)  # deney A1b: model alt sorgusu yalnız aday toplar
    zg.readme_oku({} if hafif else adaylar, terim, taranamadi)
    komsu = [] if hafif else kc.komsu_tara(sorgu, adaylar, terim, (bakilan, taranamadi, yok))
    sirali = sirala(adaylar.values(), terim, bugun)
    if not hafif and any(k["tarama"] == "ecosystems" for k in secilen):
        zg.ekosistem(sirali, taranamadi)
        sirali = sirala(sirali, terim, bugun)
    kk.ilerle(f"bitti: {sorgu[:60]} ({len(sirali)} aday)")
    return {
        "aranan": sorgu,
        "kayitta": kayit.kayitta_ara(veri, sorgu),
        "bakilan_kaynaklar": bakilan,
        "taranamadi": taranamadi,
        "bulunamayan": yok,
        "uygulanamaz": uygulanamaz,
        "komsu": komsu,
        "adaylar": sirali,
        "model": "",
    }


def tablo(sonuc: Sonuc, hepsi: bool = False) -> str:
    """Markdown tablosu (`kurallar.tablo`) ve veri kaynağı atıfları."""
    katalogdan = any("katalog" in k for k in sonuc["bakilan_kaynaklar"])
    atiflar = ["Katalog verisi: " + kc.ATIF] if katalogdan else []
    atiflar += ["Tarif verisi: " + ki.ATIF] if any(a.get("tarif") for a in sonuc["adaylar"]) else []
    return kt.tablo(sonuc, atiflar + kucuk.taze_notu(), hepsi)


def yazilan_sorgulari(ad: str) -> list[str]:
    """Kendi yazdığımız parçanın saklı sorguları (`kaynaklar.toml` `[[yazilan]]`; I-366)."""
    for y in kaynaklar.yukle().get("yazilan", []):
        if y["ad"] == ad:
            return y["aranan"]
    raise SystemExit(f"once-var-mi: kaynaklar.toml'da böyle yazılan parça yok: {temizle(ad)}")


EPILOG = """örnek: omurga once-var-mi "markdown link checker" --json
cümle = 5+ terim (model yolu açılır); Türkçe için model gerekir (sözlük İngilizce)
çıkış kodları: 0 tam, 1 hiçbir kaynak taranamadı (--olc: KALDI), 2 komut satırı hatası ya da
ölçülemedi, 3 sonuç eksik, 130 kesildi (Ctrl-C)"""


class _Ayristirici(argparse.ArgumentParser):
    """argparse'ın kendi hata iletisi de (bilinmeyen seçenek, fazladan argüman) terminale
    temizlenmiş gider (`temizle`: ham ESC ve biçim karakteri yok)."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {temizle(message)}\n")


def _ayristirici() -> argparse.ArgumentParser:
    ayr = _Ayristirici(
        prog="omurga once-var-mi", description="Yazmadan önce hazır araç ara.", epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    ayr.add_argument("sorgu", nargs="?")
    ayr.add_argument(
        "--kol", help="kolun awesome listelerini de ekle (kaynaklar.toml'daki kol adı)"
    )
    ayr.add_argument(
        "--yazilan", help="kendi yazdığımız parça: saklı sorgularıyla daha iyisi çıktı mı yokla"
    )
    ayr.add_argument("--json", action="store_true", help="brifin hazir_arac alanına uygun JSON")
    ayr.add_argument("--hepsi", action="store_true", help="tabloda bütün adaylar (varsayılan 15)")
    ayr.add_argument("--olc", action="store_true", help="altın sorgu setinde isabeti ölç (ağ)")
    ayr.add_argument(
        "--yildizli", action="store_true", help="sahibin GitHub yıldızlarını da tara (gh girişi)"
    )
    ayr.add_argument(
        "--modelsiz", action="store_true", help="uzun cümlede model yolunu (Codex CLI) kapat"
    )
    ayr.add_argument("--derin", action="store_true", help="web aramasıyla aday (LONCA_WEB; oto)")
    sinav.bayraklar(ayr)
    km.amac.bayraklar(ayr)
    return ayr


def _dogrula(ayr: argparse.ArgumentParser, arg: argparse.Namespace) -> None:
    """Komut satırı: tam bir sorgu ya da --yazilan; sorgu `SORGU_AZAMI` harfi aşmaz ve arama terimi
    taşır; --kol kaynaklar.toml'daki bir kol."""
    sorgu = (arg.sorgu or "").strip()
    if bool(arg.yazilan) == bool(sorgu):
        ayr.error("sorgu ya da --yazilan ver (yalnız biri)")
    if sorgu.startswith("--"):  # boşluklu tek argümanı argparse sorgu sanar
        ayr.error(f"sorgu '--' ile başlayamaz (seçenek mi?): {temizle(sorgu)[:60]}")
    if len(sorgu) > SORGU_AZAMI:
        ayr.error(f"sorgu en çok {SORGU_AZAMI} harf olur ({len(sorgu)})")
    terimler, dil = siralama.terimler(sorgu, kk.sozluk())
    if sorgu and not terimler and dil is None:
        ayr.error("sorgu arama terimi taşımıyor (yalnız noktalama ya da dolgu sözcüğü)")
    kollar = {a for k in kaynaklar.yukle()["kaynak"] for a in _alanlar(k)} - {"genel"}
    if arg.kol is not None and arg.kol not in kollar:
        ayr.error(f"bilinmeyen kol: {temizle(arg.kol)} (bilinenler: {', '.join(sorted(kollar))})")


def _alanlar(k: dict[str, Any]) -> list[str]:
    return k["alan"] if isinstance(k["alan"], list) else [k["alan"]]


def main(argv: list[str] | None = None) -> None:
    """Komut satırı girişi: `omurga once-var-mi`. Ctrl-C: alt süreç grupları (gh, Codex)
    kapanır, traceback basılmaz, çıkış 130; koşan ağ okumaları beklenmez."""
    try:
        _calistir(argv)
    except KeyboardInterrupt:
        cocuklari_oldur()
        print("once-var-mi: kesildi", file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(KESINTI_CIKIS)  # iş parçacığı havuzlarının koşan okumasını beklemeden


def _calistir(argv: list[str] | None) -> None:
    ayr = _ayristirici()
    arg = ayr.parse_args(argv)
    if arg.sinav:
        sinav.kos(arg.sinav, lambda s, m: tara(s, arg.kol, model=m), sinav.ayar(arg))
        return
    if arg.olc:
        sinav.altin(lambda s, m: tara(s, model=m), model=not arg.modelsiz)
    girdi = km.amac.arguman(ayr, arg)  # çağıranın amacı (sorgu verilmediyse iş sorgu olur)
    _dogrula(ayr, arg)
    kk.ILERLEME["bas"] = time.monotonic()  # stderr'e aşama satırları (stdout ve JSON temiz)
    ek: dict[str, Any] = {"yildizli": True} if arg.yildizli else {}
    if girdi or arg.derin:  # `--derin`: web açık (anahtarsızsa oto)
        ek["model"] = km.Hazir(None, girdi, arg.modelsiz, "oto" if arg.derin else None, arg.derin)
    elif arg.modelsiz:
        ek["model"] = False
    sorgular = yazilan_sorgulari(arg.yazilan) if arg.yazilan else [arg.sorgu]
    sonuclar = [tara(s, arg.kol, **ek) for s in sorgular]
    if arg.json:
        cikti = [kt.json_izdusumu(s) for s in sonuclar]
        print(json.dumps(cikti if arg.yazilan else cikti[0], ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(tablo(s, arg.hepsi) for s in sonuclar))
    if not all(s["bakilan_kaynaklar"] for s in sonuclar):
        sys.exit("once-var-mi: hiçbir kaynak taranamadı; sonuç yok sayılır")
    if any(kt.eksik_nedenleri(s) for s in sonuclar):  # "yok" değil "bakılamadı"
        print("once-var-mi: SONUÇ EKSİK (çıkış 3); nedenler tablonun başında", file=sys.stderr)
        sys.exit(EKSIK_CIKIS)


if __name__ == "__main__":
    main()
