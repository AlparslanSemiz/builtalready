"""`uv run python -m omurga once-var-mi "<sorgu>" | --yazilan <ad> | --olc | --sinav <dosya>
[--kol <ad>] [--json] [--yildizli] [--modelsiz] [--derin] [--amac … --kisit … --haric … --bicim …
--ihtiyac-json <dosya|->]`: yazmadan önce hazır aracı arar (yetenekler §7, I-358, I-360, I-366).
Tarama modelsiz, anahtarsız uçlar (`omurga/kaynaklar.toml`, `kaynaklari.py`, `zengin.py`). Tek
sözcük değilse model yolu (`model.py`; `--modelsiz` kapatır); `--derin`: amaç belirtimi
(`amac.py`), web'de iki aile (`web.py`) ve hakem (`hakem.py`). Sıralama yalnız yıldız değildir.
Depoya yazmaz, kabuk açmaz; hata veren kaynak "taranamadı" olur, değer uydurulmaz. Kararı model
verir (`.claude/skills/once-var-mi/SKILL.md`). `--olc`, `--sinav`: `sinav`."""

import functools
import json
import os
import signal
import sys
import time
from datetime import UTC, datetime
from typing import Any

from omurga.kesif import butce, hak, hakem, kayit, komut, kucuk, sinav, toplu, web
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
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import kosul
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar.siralama import kumeler, olu_geriye, sirala
from omurga.kesif.kurallar.temel import REPO_ADI, Aday, ekle, liste_ara, temizle
from omurga.kesif.onbellek import bir_kez, github, kosu

__all__ = ["REPO_ADI", "Taranamadi"]  # sınamalar ve çağıranlar buradan alır
KESINTI_CIKIS, SONLANDIRMA_CIKIS = 130, 143  # Ctrl-C (128 + SIGINT); süre kutusu (128 + SIGTERM)
KESILDI = "once-var-mi: KESİLDİ, sonuç yok (tarama bitmedi; bu 'araç yok' demek değil)"
EKSIK_CIKIS = 3  # sonuç eksik: GitHub araması ya da istenen model yolu düşük, ya da aday yok
TURKCE_UYARI = "Türkçe sorgu modelsiz zayıf, İngilizce sor (model yolu kapalı ya da kullanılamadı)"
# `tara` çıktısı: aranan, kayitta, bakilan_kaynaklar, adaylar, ... (JSON'a gider)
Sonuc = dict[str, Any]


def kaynaklari_sec(veri: dict[str, Any], kol: str | None = None) -> list[dict[str, Any]]:
    """Yoklanacaklar (`tarama` alanı olanlar): genel olanlar + `--kol` verilirse onunkiler."""
    secilen = []
    for k in veri["kaynak"]:
        alan = set(komut.alanlar(k))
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
    """Önce veri tabanı, sonra dış kaynaklar; tek sözcük değilse model yolu (`model`: açık, kapalı,
    önceden alınmış öneri ya da `km.Hazir`: çağıranın amacıyla; kapalıysa nedeni yazılır); aranan,
    kayitta, bakılan, taranamadı, adaylar, model. Koşu içinde aynı ağ isteği bir kez gider."""
    veri, on = kaynaklar.yukle(), km.Hazir.kur(model)

    def tek(q: str) -> Sonuc:
        return _tara(veri, q, kol, yildizli)

    with kosu(), butce.kayit() as arama:
        if not on.kapali and (on.girdi is not None or km.modele_sorulur(sorgu)):
            with butce.modelli(sorgu):  # özgün sorgu alt sorgulara pay bırakır
                sonuc = km.genislet(sorgu, tek, on=on)
            if "model" in sonuc["bakilan_kaynaklar"]:  # alt sorgular hafifti: birleşimde bir kez
                zg.ekosistem(sonuc["adaylar"], sonuc["taranamadi"])
        else:
            sonuc = km.amac.modelsiz(sorgu, tek, on.girdi)
            if km.modele_sorulur(sorgu):
                sonuc["model"] = "model yolu kullanılamadı: kapalı (--modelsiz)"
        web.ekle(sonuc, sorgu, on.web)  # `LONCA_WEB` ya da `--derin`; kapalıyken boş
        zg.tazele(sonuc)  # bugünkü ad ve ölçü: aynı depo iki kez çıkmaz, arşivli belli olur
        sonuc["adaylar"] = olu_geriye(sonuc["adaylar"], datetime.now(UTC).date())
        hakemli = not on.kapali and km.amac.acik(on.derin)  # düşerse hüküm yok, sonuç tam
        kk.ilerle("puanlıyor: deps.dev, kalite")
        depsdev = any(k["tarama"] == "depsdev" for k in kaynaklari_sec(veri, kol))
        puan = (sonuc["adaylar"], sonuc["bakilan_kaynaklar"], sonuc["taranamadi"])
        yan = functools.partial(zg.puanla, *puan) if depsdev else None  # I-408: dizinle eşzamanlı
        ky.ekle(sonuc, sorgu, "derin" if on.derin else "havuz" if hakemli else "", yan)  # I-409
        if hakemli:
            zg.tazele(sonuc, havuz_adlari(sonuc))  # sonradan eklenen kanal adayları da tekil
            toplu.readme_onoku(havuz_adlari(sonuc))  # hakemin README'leri tek tek değil, toplu
            hakem.degerlendir(sonuc, derin=on.derin)
        kayit.isaretle(veri, sonuc)
    return _kapanis(sonuc, sorgu, arama)


def _kapanis(sonuc: Sonuc, sorgu: str, arama: dict[str, list[str]]) -> Sonuc:
    """Arama sayısı, hak bitmesi (tek neden), Türkçe modelsiz uyarısı ve eksik nedenleri."""
    if arama["kullanilan"] or arama["atlanan"]:
        sonuc["arama"] = {"ozet": butce.ozet(arama), **arama}  # sayı ve sorgular (JSON)
    hak.isle(sonuc)  # hak bittiyse aday aday notlar yerine tek neden
    if kosul.turkce_mi(sorgu) and "model" not in sonuc["bakilan_kaynaklar"]:  # sözlük İngilizce
        sonuc.setdefault("eksik_ek", []).append(TURKCE_UYARI)
    sonuc["eksik_nedenleri"] = kt.eksik_nedenleri(sonuc)
    sonuc["eksik"] = bool(sonuc["eksik_nedenleri"])
    return sonuc


def havuz_adlari(sonuc: Sonuc) -> list[str]:
    """Hakem havuzunun önceden okunacak adları: ilk `kh.HAVUZ` aday, web, dizin ve kanal adları
    (havuzun kesin kuruluşu `hakem`'de; burada yalnız README toplu okunur)."""
    ekler = [w["ad"] for w in (sonuc.get("web") or {}).get("adaylar", [])]
    ekler += [*sonuc.get("dizin_komsu", []), *sonuc.get("kanal_havuz", [])]
    return [a["ad"] for a in sonuc["adaylar"][: kh.HAVUZ]] + [
        e for e in ekler if isinstance(e, str)
    ]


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
    kk.ilerle(f"arıyor: {sorgu[:60]}")
    secilen = kaynaklari_sec(veri, kol)
    ekler = [{"ad": "yıldızlı", "tarama": "yildizli"}] if yildizli else []
    taranan = [k for k in secilen if k["tarama"] not in ("depsdev", "ecosystems")] + ekler
    adaylar, bakilan, taranamadi, uygulanamaz = _kaynaklardan(taranan, sorgu)
    kk.ilerle(f"zenginleştiriyor: {len(adaylar)} aday")
    hafif = butce.hafif(sorgu)  # A1b: model alt sorgusu yalnız aday toplar
    yok = [] if hafif and hak.kisik() else zg.zenginlestir(adaylar, taranamadi)
    kc.katalogdan_doldur(adaylar, yok)
    terim, bugun = kumeler(sorgu, kk.sozluk()), datetime.now(UTC).date()
    zg.readme_oku({} if hafif else adaylar, terim, taranamadi)
    komsu = [] if hafif else kc.komsu_tara(sorgu, adaylar, terim, (bakilan, taranamadi, yok))
    sirali = sirala(adaylar.values(), terim, bugun)
    if not hafif and any(k["tarama"] == "ecosystems" for k in secilen):
        zg.ekosistem(sirali, taranamadi)
        sirali = sirala(sirali, terim, bugun)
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


def main(argv: list[str] | None = None) -> None:
    """Komut satırı girişi: `omurga once-var-mi`. Ctrl-C ya da süre kutusunun SIGTERM'ü: alt süreç
    grupları (gh, Codex) kapanır, traceback basılmaz, stdout'a `KESILDI` (boş çıktı "aday yok"
    sanılmasın), çıkış 130 ya da 143; koşan ağ okumaları beklenmez."""
    onceki = signal.signal(signal.SIGTERM, lambda *_: _kes(SONLANDIRMA_CIKIS))
    try:
        _calistir(argv)
    except KeyboardInterrupt:
        _kes(KESINTI_CIKIS)
    finally:
        signal.signal(signal.SIGTERM, onceki)


def _kes(kod: int) -> None:
    cocuklari_oldur()
    print(KESILDI, flush=True)
    print("once-var-mi: kesildi", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(kod)  # iş parçacığı havuzlarının koşan okumasını beklemeden


def _calistir(argv: list[str] | None) -> None:
    ayr = komut.ayristirici()
    arg = ayr.parse_args(argv)
    if arg.sinav:
        sinav.kos(arg.sinav, lambda s, m: tara(s, arg.kol, model=m), sinav.ayar(arg))
        return
    if arg.olc:
        sinav.altin(lambda s, m: tara(s, model=m), model=not arg.modelsiz)
    girdi = km.amac.arguman(ayr, arg)  # çağıranın amacı (sorgu verilmediyse iş sorgu olur)
    komut.dogrula(ayr, arg)
    kk.ILERLEME["bas"] = time.monotonic()  # stderr'e aşama satırları (stdout ve JSON temiz)
    kk.ilerle(f"başladı: {temizle(arg.sorgu or arg.yazilan)[:60]}")
    komut.hiz_ac()
    ek: dict[str, Any] = {"yildizli": True} if arg.yildizli else {}
    if girdi or arg.derin:  # `--derin`: web açık (anahtarsızsa oto)
        ek["model"] = km.Hazir(None, girdi, arg.modelsiz, web.derin(arg.derin), arg.derin)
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
