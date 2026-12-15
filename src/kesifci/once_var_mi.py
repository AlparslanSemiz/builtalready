"""`uv run python -m omurga once-var-mi "<sorgu>" | --yazilan <ad> | --olc | --sinav <dosya>
[--kol <ad>] [--json] [--yildizli] [--modelsiz]`: yazmadan önce, iş büyüyünce ve yazdıktan sonra
dönemsel olarak hazır aracı arar (yetenekler §7, I-358, I-360, I-366). Tarama modelsizdir ve
yalnız anahtarsız uçları okur (kaynaklar `omurga/kaynaklar.toml`; okumalar `kaynaklari.py`):
GitHub arama (sorgu varyantlarıyla), npm, crates.io, awesome listelerinde başlık araması, Hacker
News, yerel katalog; zenginleştirme ecosyste.ms ve deps.dev. Uzun cümlede model yolu (`model`:
abonelikteki Codex CLI kısa sorgu ve ad tahmini verir, aday uyduramaz; `--modelsiz` kapatır).
`--yildizli` sahibin GitHub yıldızlarını da tarar (isteğe bağlı; `--olc` hiç kullanmaz). Sıralama
yalnız yıldız değildir (`kurallar/siralama.py`). Depoya yazmaz, kabuk açmaz. Hata veren kaynak
"taranamadı" olur; değer uydurulmaz, bilinmeyen hücre "?". Kararı (kullan · fork · parca · yaz)
model verir: `.claude/skills/once-var-mi/SKILL.md`. `--olc`: altın sorgu setinde isabet
(`sinav.altin`, `olcum`); `--sinav`: kalıcı sınav (`sinav`)."""

import argparse
import functools
import json
import sys
import time
from datetime import UTC, datetime
from typing import Any

from omurga.kesif import ihtiyac as ki
from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif import paketler as kp
from omurga.kesif import sinav
from omurga.kesif._dis import (
    BICIM_HATASI,
    Taranamadi,
    Uygulanamaz,
    kaynaklar,
)
from omurga.kesif.kurallar.paket import paket_notu
from omurga.kesif.kurallar.siralama import kalite_notlari, komsu_konular, kumeler, sirala
from omurga.kesif.kurallar.temel import OLCULER, REPO_ADI, Aday, ekle, gecen, kelimeler, liste_ara
from omurga.kesif.onbellek import bir_kez, github, kosu

__all__ = ["REPO_ADI", "Taranamadi"]  # sınamalar ve çağıranlar buradan alır
KOMSU_AZAMI = 3
SUTUNLAR = ("aday", "yıldız", "son itme", "son sürüm", "lisans", "kullanım", "açık kayıt", "sahip")
SUTUNLAR += ("scorecard", "kalite notu", "kaynak", "bizde")
Sonuc = dict[
    str, Any
]  # `tara` çıktısı: aranan, kayitta, bakilan_kaynaklar, adaylar, ... (JSON'a gider)


def kaynaklari_sec(veri: dict[str, Any], kol: str | None = None) -> list[dict[str, Any]]:
    """Yoklanacaklar (`tarama` alanı olanlar): genel olanlar + `--kol` verilirse onunkiler."""
    secilen = []
    for k in veri["kaynak"]:
        alan = set(k["alan"] if isinstance(k["alan"], list) else [k["alan"]])
        if k.get("tarama") and {"genel", kol} & alan:
            secilen.append(k)
    return secilen


def kayitta_ara(veri: dict[str, Any], sorgu: str) -> list[tuple[str, str, str, str]]:
    """Önce kendi veri tabanımız: adı, url'si ya da ne_icin'i sorguya uyan kayıt ve elenenler."""
    sozler = kelimeler(sorgu)
    esik = (len(sozler) + 1) // 2
    bulunan = []
    for e in veri["kaynak"] + veri.get("elenen", []):
        aciklama = e.get("ne_icin") or e.get("neden", "")
        metin = " ".join((e["ad"].replace("-", " "), e["url"].replace("-", " "), aciklama))
        if gecen(sozler, metin) >= esik:
            bulunan.append((e.get("durum") or "elendi", e["ad"], e["url"], aciklama))
    return bulunan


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
        adaylar, bayat = kp.brew_ara(kumeler(sorgu, kk.sozluk()))
        if bayat:  # anahtarda "/": ölçümde "taranamadı" değil, not (önbellekten geldi)
            taranamadi[f"{k['ad']}/önbellek"] = f"{bayat} (ağdan tazelenemedi)"
        return adaylar
    yol = f"repos/{kaynaklar.repo_adi(k['url'])}/readme"
    return liste_ara(bir_kez(repr(("liste", yol)), lambda: github(yol, ham=True)), sorgu)


def tara(sorgu: str, kol: str | None = None, yildizli: bool = False, model: bool = True) -> Sonuc:
    """Önce veri tabanı, sonra dış kaynaklar; uzun cümlede model yolu (`model`, `model`
    kapalıysa nedeni yazılır); aranan, kayitta, bakılan, taranamadı, adaylar, model. Koşu içinde
    aynı ağ isteği bir kez gider (`onbellek.kosu`)."""
    veri = kaynaklar.yukle()
    with kosu():
        if km.cumle_mi(sorgu) and model:
            sonuc = km.genislet(sorgu, lambda q: _tara(veri, q, kol, yildizli))
        else:
            sonuc = _tara(veri, sorgu, kol, yildizli)
            if km.cumle_mi(sorgu):
                sonuc["model"] = "model yolu kullanılamadı: kapalı (--modelsiz)"
        kk.ilerle("deps.dev puanı")
        if any(k["tarama"] == "depsdev" for k in kaynaklari_sec(veri, kol)):
            kk.puanla(sonuc["adaylar"], sonuc["bakilan_kaynaklar"], sonuc["taranamadi"])
    durum, bugun = kaynaklar.kayit_durumu(veri), datetime.now(UTC).date()
    for a in sonuc["adaylar"]:
        a["kalite"] = ", ".join(
            kalite_notlari(a, bugun) + paket_notu(a) + kc.katalog_notu(a) + ki.tarif_notu(a)
        )
        a["bizde"] = durum.get(a["ad"].lower()) or durum.get(kaynaklar.anahtar(a["link"]), "")
        a.pop("readme_giris", None)  # güvenilmeyen README metni yalnız sıralamada; çıktıya girmez
    return sonuc


def _tara(veri: dict[str, Any], sorgu: str, kol: str | None, yildizli: bool) -> Sonuc:
    """Tek sorgunun modelsiz taraması (kalite notu, "bizde" ve deps.dev puanı `tara`da). Kaynaklar
    eşzamanlı taranır, sonuçları kaynak sırasıyla birleşir (çıktı sıralı koşuyla aynı)."""
    kk.ilerle(f"taranıyor: {sorgu[:60]}")
    adaylar, bakilan, taranamadi, uygulanamaz = {}, [], {}, {}
    secilen = kaynaklari_sec(veri, kol)
    ekler = [{"ad": "yıldızlı", "tarama": "yildizli"}] if yildizli else []
    taranan = [k for k in secilen if k["tarama"] not in ("depsdev", "ecosystems")] + ekler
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
    kk.zenginlestir(adaylar, taranamadi)
    kc.katalogdan_doldur(adaylar, taranamadi)
    terim, bugun = kumeler(sorgu, kk.sozluk()), datetime.now(UTC).date()
    kk.readme_oku(adaylar, terim, taranamadi)
    komsu = komsu_tara(sorgu, adaylar, terim, (bakilan, taranamadi))
    sirali = sirala(adaylar.values(), terim, bugun)
    if any(k["tarama"] == "ecosystems" for k in secilen):
        kk.ekosistem(sirali, taranamadi)
        sirali = sirala(sirali, terim, bugun)
    kk.ilerle(f"bitti: {sorgu[:60]} ({len(sirali)} aday)")
    return {
        "aranan": sorgu,
        "kayitta": kayitta_ara(veri, sorgu),
        "bakilan_kaynaklar": bakilan,
        "taranamadi": taranamadi,
        "uygulanamaz": uygulanamaz,
        "komsu": komsu,
        "adaylar": sirali,
        "model": "",
    }


def komsu_tara(
    sorgu: str,
    adaylar: dict[str, Aday],
    terim: list[set[str]],
    durum: tuple[list[str], dict[str, str]],
) -> list[str]:
    """Etrafına da bak (I-397): ilk adayların sık konularıyla en çok `KOMSU_AZAMI` ek arama (önce
    yerel katalogda, yoksa GitHub'da: `katalog.konu_tara`);
    bulunan aday "komşu (topic:…)" işaretlenir. Aranan konuları döndürür."""
    bakilan, taranamadi = durum
    ilk = sirala(adaylar.values(), terim, datetime.now(UTC).date())[:10]
    konular = komsu_konular(ilk, terim, set(kk.sozluk()["genel_konular"]), KOMSU_AZAMI)
    try:
        for konu in konular:
            ekle(adaylar, kc.konu_tara(sorgu, konu), f"komşu (topic:{konu})")
    except (Taranamadi, *BICIM_HATASI) as hata:
        taranamadi["komşu"] = str(hata)[:200]
        return konular
    kc.katalogdan_doldur(adaylar, taranamadi)  # katalogdan gelen komşuların bayat ölçüleri
    if konular:
        bakilan.append("komşu")
    return konular


def hucre(metin: object) -> str:
    """Metni Markdown tablo hücresine güvenli biçime çevirir."""
    return str(metin).replace("|", "\\|").replace("\n", " ")


def tablo(sonuc: Sonuc) -> str:
    """Markdown tablosu ve altında bakılan ve taranamayan kaynaklar."""
    satirlar = [f"Aranan: {hucre(sonuc['aranan'])}", "", "Kayıtta (omurga/kaynaklar.toml):"]
    satirlar += [f"- {d}: [{ad}]({url}) {hucre(n)}" for d, ad, url, n in sonuc["kayitta"]] or [
        "- eşleşen kayıt yok"
    ]
    satirlar += ["", "| " + " | ".join(SUTUNLAR) + " |", "|" + "---|" * len(SUTUNLAR)]
    for a in sonuc["adaylar"]:
        olculer = (a.get(k, "?") for k in OLCULER)
        degerler = (
            f"[{a['ad']}]({a['link']})",
            *olculer,
            a.get("kalite", ""),
            ", ".join(a["kaynak"]),
            a.get("bizde", ""),
        )
        satirlar.append("| " + " | ".join(hucre(d) for d in degerler) + " |")
    if not sonuc["adaylar"]:
        satirlar.append("| (aday yok) |" + " |" * (len(SUTUNLAR) - 1))
    satirlar += [
        "",
        "`?`: bakılmadı ya da kaynak vermedi; `yok`: kaynak boş döndü.",
        "Bakılan kaynaklar: " + (", ".join(sonuc["bakilan_kaynaklar"]) or "hiçbiri"),
        *(
            ["Katalog verisi: " + kc.ATIF]
            if any("katalog" in k for k in sonuc["bakilan_kaynaklar"])
            else []
        ),
        *(["Tarif verisi: " + ki.ATIF] if any(a.get("tarif") for a in sonuc["adaylar"]) else []),
        "Şunlara da bakıldı (komşu konular): "
        + (", ".join(f"topic:{k}" for k in sonuc.get("komsu", [])) or "yok"),
    ]
    satirlar += [hucre(sonuc["model"])] if sonuc.get("model") else []
    satirlar += [f"Taranamadı: {ad} ({hucre(neden)})" for ad, neden in sonuc["taranamadi"].items()]
    satirlar += [
        f"Uygulanamadı (kaynak sorguyu kabul etmedi ya da bu makinede yok): {ad} ({hucre(neden)})"
        for ad, neden in sonuc.get("uygulanamaz", {}).items()
    ]
    return "\n".join(satirlar)


def yazilan_sorgulari(ad: str) -> list[str]:
    """Kendi yazdığımız parçanın saklı sorguları (`kaynaklar.toml` `[[yazilan]]`; I-366)."""
    for y in kaynaklar.yukle().get("yazilan", []):
        if y["ad"] == ad:
            return y["aranan"]
    raise SystemExit(f"once-var-mi: kaynaklar.toml'da böyle yazılan parça yok: {ad}")


def _ayristirici() -> argparse.ArgumentParser:
    ayr = argparse.ArgumentParser(
        prog="omurga once-var-mi", description="Yazmadan önce hazır araç ara."
    )
    ayr.add_argument("sorgu", nargs="?")
    ayr.add_argument(
        "--kol", help="kolun awesome listelerini de ekle (kaynaklar.toml'daki kol adı)"
    )
    ayr.add_argument(
        "--yazilan", help="kendi yazdığımız parça: saklı sorgularıyla daha iyisi çıktı mı yokla"
    )
    ayr.add_argument("--json", action="store_true", help="brifin hazir_arac alanına uygun JSON")
    ayr.add_argument("--olc", action="store_true", help="altın sorgu setinde isabeti ölç (ağ)")
    ayr.add_argument(
        "--yildizli", action="store_true", help="sahibin GitHub yıldızlarını da tara (gh girişi)"
    )
    ayr.add_argument(
        "--modelsiz", action="store_true", help="uzun cümlede model yolunu (Codex CLI) kapat"
    )
    sinav.bayraklar(ayr)
    return ayr


def main(argv: list[str] | None = None) -> None:
    """Komut satırı girişi: `omurga once-var-mi`."""
    ayr = _ayristirici()
    arg = ayr.parse_args(argv)
    if arg.sinav:
        ayar = sinav.Ayar(arg.ayrinti, arg.onbellek, model=not arg.modelsiz)
        sinav.kos(arg.sinav, lambda s, m: tara(s, arg.kol, model=m), ayar)
        return
    if arg.olc:
        sinav.altin(lambda s, m: tara(s, model=m), model=not arg.modelsiz)
    if bool(arg.yazilan) == bool(arg.sorgu and arg.sorgu.strip()):
        ayr.error("ya sorgu ya --yazilan ver (ikisi birden değil)")
    kk.ILERLEME["bas"] = time.monotonic()  # stderr'e aşama satırları (stdout ve JSON temiz)
    ek = {"yildizli": True} if arg.yildizli else {}
    ek |= {"model": False} if arg.modelsiz else {}
    sorgular = yazilan_sorgulari(arg.yazilan) if arg.yazilan else [arg.sorgu]
    sonuclar = [tara(s, arg.kol, **ek) for s in sorgular]
    if arg.json:
        print(json.dumps(sonuclar if arg.yazilan else sonuclar[0], ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(tablo(s) for s in sonuclar))
    if not all(s["bakilan_kaynaklar"] for s in sonuclar):
        sys.exit("once-var-mi: hiçbir kaynak taranamadı; sonuç yok sayılır")


if __name__ == "__main__":
    main()
