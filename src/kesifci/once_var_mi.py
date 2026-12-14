"""`uv run python -m omurga once-var-mi "<sorgu>" | --yazilan <ad> [--kol <ad>] [--json]`: yazmadan
önce, iş büyüyünce ve yazdıktan sonra dönemsel olarak hazır aracı arar (yetenekler §7, I-358, I-360,
I-366).

Modelsizdir ve yalnız anahtarsız uçları okur (kaynaklar `omurga/kaynaklar.toml`): GitHub arama (`gh`
kuruluysa onunla, yoksa anahtarsız REST), awesome listelerinde başlık araması, Hacker News Algolia,
deps.dev (Scorecard puanı). Hiçbir şey yazmaz, kabuk açmaz (`gh` yalnız `baglayicilar/github.py`
üzerinden, liste argümanıyla çağrılır). Hata veren kaynak "taranamadı" olur; değer uydurulmaz,
bilinmeyen hücre "?". Kararı (kullan · fork · parca · yaz) model verir:
`.claude/skills/once-var-mi/SKILL.md`."""

import argparse
import functools
import json
import re
import sys
import urllib.parse

from omurga import kaynaklar
from omurga.ag import BICIM_HATASI, Taranamadi, getir, github, json_oku
from omurga.baglayicilar import sema
from omurga.baglayicilar.dosya import toml_oku
from omurga.kurallar.kesif import (
    OLCULER,
    aday_linkten,
    aday_repodan,
    ekle,
    gecen,
    kelimeler,
    liste_ara,
    olcum_raporu,
    varyantlar,
)

GITHUB_AZAMI, HN_AZAMI, ZENGIN_AZAMI, SCORECARD_AZAMI = 10, 5, 12, 5
REPO_ADI = re.compile(r"(?!.*\.\.)[\w.-]+/[\w.-]+")  # iki nokta yok: yol dışına çıkılmaz
ALTIN, SOZLUK = "omurga/altin_sorgular.toml", "omurga/kesif_sozluk.toml"
SUTUNLAR = (
    "aday",
    "yıldız",
    "son itme",
    "lisans",
    "açık kayıt",
    "sahip",
    "scorecard",
    "kaynak",
    "bizde",
)


@functools.cache
def sozluk():
    """Sorgu genişletme sözlüğü (`SOZLUK`; repo içi, şemalı)."""
    veri = toml_oku(SOZLUK)
    if sorunlar := sema.denetleyici("kesif_sozluk")(veri):
        raise SystemExit(f"once-var-mi: {SOZLUK} şemaya uymuyor: {sorunlar}")
    return veri


def github_ara(sorgu):
    """GitHub repo araması, sorgu varyantlarıyla (`varyantlar`); adayın `eslesme`'si kaç varyantta
    çıktığıdır (arama oran sınırını `ag.github` gözetir); hepsi taranamazsa kaynak taranamadı."""
    adaylar, hatalar = {}, []
    for q, sira in varyantlar(sorgu, sozluk()):
        parametre = {"q": q, "per_page": GITHUB_AZAMI} | ({"sort": sira} if sira else {})
        try:
            veri = json_oku(github("search/repositories", parametre))
            for r in veri.get("items", []):
                a = adaylar.setdefault(r["full_name"].lower(), aday_repodan(r) | {"eslesme": 0})
                a["eslesme"] += 1
        except (Taranamadi, *BICIM_HATASI) as hata:
            hatalar.append(f"{q}: {hata}")
    if hatalar and not adaylar:
        raise Taranamadi("; ".join(hatalar)[:300])
    return list(adaylar.values())


def hn_ara(sorgu):
    """Hacker News (Algolia) aramasından adayları getirir."""
    adres = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
        {"query": sorgu, "tags": "story", "hitsPerPage": HN_AZAMI}
    )
    adaylar = []
    for h in json_oku(getir(adres)).get("hits", []):
        link = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        aday = aday_linkten(h.get("title") or link, link)
        aday["hn"] = f"{h.get('points', '?')} puan"
        adaylar.append(aday)
    return adaylar


def scorecard(repo):
    """deps.dev proje kaydındaki OpenSSF Scorecard puanı; kayıt yoksa "yok"."""
    try:
        proje = urllib.parse.quote(f"github.com/{repo}", safe="")
        veri = json_oku(getir(f"https://api.deps.dev/v3/projects/{proje}"))
    except Taranamadi as hata:
        if "404" in str(hata):
            return "yok"
        raise
    puan = (veri.get("scorecard") or {}).get("overallScore")
    return "yok" if puan is None else str(puan)


def kaynaklari_sec(veri, kol=None):
    """Yoklanacaklar (`tarama` alanı olanlar): genel olanlar + `--kol` verilirse onunkiler."""
    secilen = []
    for k in veri["kaynak"]:
        alan = set(k["alan"] if isinstance(k["alan"], list) else [k["alan"]])
        if k.get("tarama") and {"genel", kol} & alan:
            secilen.append(k)
    return secilen


def kayitta_ara(veri, sorgu):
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


def tara(sorgu, kol=None):
    """Önce veri tabanı, sonra dış kaynaklar; aranan, kayitta, bakılan, taranamadı, adaylar."""
    veri = kaynaklar.yukle()
    adaylar, bakilan, taranamadi = {}, [], {}
    secilen = kaynaklari_sec(veri, kol)
    for k in secilen:
        if k["tarama"] == "depsdev":
            continue
        try:
            if k["tarama"] == "github-arama":
                ekle(adaylar, github_ara(sorgu), k["ad"])
            elif k["tarama"] == "hn":
                ekle(adaylar, hn_ara(sorgu), k["ad"])
            else:
                readme = github(f"repos/{kaynaklar.repo_adi(k['url'])}/readme", ham=True)
                ekle(adaylar, liste_ara(readme, sorgu), k["ad"])
            bakilan.append(k["ad"])
        except Taranamadi as hata:
            taranamadi[k["ad"]] = str(hata)
        except BICIM_HATASI as hata:
            taranamadi[k["ad"]] = f"cevap beklenen biçimde değil ({type(hata).__name__})"
    zenginlestir(adaylar, taranamadi)
    if any(k["tarama"] == "depsdev" for k in secilen):
        puanla(adaylar, bakilan, taranamadi)
    durum = kaynaklar.kayit_durumu(veri)
    for a in adaylar.values():
        a["bizde"] = durum.get(a["ad"].lower()) or durum.get(kaynaklar.anahtar(a["link"]), "")
    sirali = sorted(
        adaylar.values(),
        key=lambda a: (
            -len(a["kaynak"]),
            -a.get("eslesme", 0),
            -(a["yildiz"] if isinstance(a["yildiz"], int) else -1),
        ),
    )
    return {
        "aranan": sorgu,
        "kayitta": kayitta_ara(veri, sorgu),
        "bakilan_kaynaklar": bakilan,
        "taranamadi": taranamadi,
        "adaylar": sirali,
    }


def zenginlestir(adaylar, taranamadi):
    """Listeden ya da HN'den gelen GitHub reposunun ölçülerini repo uç noktasından doldurur."""
    eksik = [a for a in adaylar.values() if a["yildiz"] == "?" and REPO_ADI.fullmatch(a["ad"])]
    for a in eksik[:ZENGIN_AZAMI]:
        try:
            dolu = aday_repodan(json_oku(github(f"repos/{a['ad']}")))
            a.update({k: v for k, v in dolu.items() if k not in ("kaynak", "scorecard")})
        except Taranamadi as hata:
            taranamadi[f"repos/{a['ad']}"] = str(hata)
        except BICIM_HATASI as hata:
            taranamadi[f"repos/{a['ad']}"] = f"cevap beklenen biçimde değil ({type(hata).__name__})"


def puanla(adaylar, bakilan, taranamadi):
    """En çok yıldızlı GitHub adaylarına deps.dev Scorecard puanı."""
    repolar = [a for a in adaylar.values() if isinstance(a["yildiz"], int)]
    repolar.sort(key=lambda a: -a["yildiz"])
    if not repolar:
        return  # bakılacak aday yok: deps.dev "bakıldı" sayılmaz
    try:
        for a in repolar[:SCORECARD_AZAMI]:
            a["scorecard"] = scorecard(a["ad"])
        bakilan.append("deps.dev")
    except Taranamadi as hata:
        taranamadi["deps.dev"] = str(hata)
    except BICIM_HATASI as hata:
        taranamadi["deps.dev"] = f"cevap beklenen biçimde değil ({type(hata).__name__})"


def hucre(metin):
    """Metni Markdown tablo hücresine güvenli biçime çevirir."""
    return str(metin).replace("|", "\\|").replace("\n", " ")


def tablo(sonuc):
    """Markdown tablosu ve altında bakılan ve taranamayan kaynaklar."""
    satirlar = [f"Aranan: {hucre(sonuc['aranan'])}", "", "Kayıtta (omurga/kaynaklar.toml):"]
    satirlar += [f"- {d}: [{ad}]({url}) {hucre(n)}" for d, ad, url, n in sonuc["kayitta"]] or [
        "- eşleşen kayıt yok"
    ]
    satirlar += ["", "| " + " | ".join(SUTUNLAR) + " |", "|" + "---|" * len(SUTUNLAR)]
    for a in sonuc["adaylar"]:
        olculer = (a[k] for k in OLCULER)
        degerler = (
            f"[{a['ad']}]({a['link']})",
            *olculer,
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
    ]
    satirlar += [f"Taranamadı: {ad} ({hucre(neden)})" for ad, neden in sonuc["taranamadi"].items()]
    return "\n".join(satirlar)


def yazilan_sorgulari(ad):
    """Kendi yazdığımız parçanın saklı sorguları (`kaynaklar.toml` `[[yazilan]]`; I-366)."""
    for y in kaynaklar.yukle().get("yazilan", []):
        if y["ad"] == ad:
            return y["aranan"]
    raise SystemExit(f"once-var-mi: kaynaklar.toml'da böyle yazılan parça yok: {ad}")


def olc():
    """Altın sette (`ALTIN`) ilk 10 isabeti; çıkış: 0 GEÇER, 1 KALDI, 2 ÖLÇÜLEMEDİ (kesif.
    olcum_raporu). Canlı koşudur, ağ ister; CI'da koşmaz (kota). Önbellek yok."""
    veri = toml_oku(ALTIN)
    if sorunlar := sema.denetleyici("altin_sorgular")(veri):
        raise SystemExit(f"once-var-mi: {ALTIN} şemaya uymuyor: {sorunlar}")
    rapor, kod = olcum_raporu([(s, tara(s["metin"])) for s in veri["sorgu"]])
    print(rapor)
    sys.exit(kod)


def main(argv=None):
    """Komut satırı girişi: `omurga once-var-mi`."""
    ayr = argparse.ArgumentParser(
        prog="omurga once-var-mi", description="Yazmadan önce hazır araç ara (modelsiz)."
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
    arg = ayr.parse_args(argv)
    if arg.olc:
        olc()
        return
    if bool(arg.yazilan) == bool(arg.sorgu and arg.sorgu.strip()):
        ayr.error("ya sorgu ya --yazilan ver (ikisi birden değil)")
    sonuclar = [
        tara(s, arg.kol) for s in (yazilan_sorgulari(arg.yazilan) if arg.yazilan else [arg.sorgu])
    ]
    if arg.json:
        print(json.dumps(sonuclar if arg.yazilan else sonuclar[0], ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(tablo(s) for s in sonuclar))
    if not all(s["bakilan_kaynaklar"] for s in sonuclar):
        sys.exit("once-var-mi: hiçbir kaynak taranamadı; sonuç yok sayılır")


if __name__ == "__main__":
    main()
