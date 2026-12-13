"""`uv run python -m omurga once-var-mi "<sorgu>" | --yazilan <ad> [--kol <ad>] [--json]`: yazmadan önce, iş büyüyünce ve
yazdıktan sonra dönemsel olarak hazır aracı arar (yetenekler §7, I-358, I-360, I-366).

Modelsizdir ve yalnız anahtarsız uçları okur (kaynaklar `omurga/kaynaklar.toml`): GitHub arama (`gh` kuruluysa onunla, yoksa
anahtarsız REST), awesome listelerinde başlık araması, Hacker News Algolia, deps.dev (Scorecard puanı). Hiçbir şey yazmaz,
kabuk açmaz (`gh` yalnız `omurga/gh.py` üzerinden, liste argümanıyla çağrılır). Hata veren kaynak "taranamadı" olur;
değer uydurulmaz, bilinmeyen hücre "?".
Kararı (kullan · fork · parca · yaz) model verir: `.claude/skills/once-var-mi/SKILL.md`."""

import argparse
import json
import re
import sys
import urllib.parse

from omurga import kaynaklar
from omurga.ag import BICIM_HATASI, Taranamadi, getir, github, json_oku

GITHUB_AZAMI, LISTE_AZAMI, HN_AZAMI, ZENGIN_AZAMI, SCORECARD_AZAMI = 10, 6, 5, 12, 5
REPO_ADI = re.compile(r"(?!.*\.\.)[\w.-]+/[\w.-]+")  # iki nokta yok: yol dışına çıkılmaz
GITHUB_LINKI = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
LISTE_SATIRI = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")
SUTUNLAR = ("aday", "yıldız", "son itme", "lisans", "açık kayıt", "sahip", "scorecard", "kaynak", "bizde")


def aday_repodan(r):
    """GitHub repo nesnesinden aday satırı; olmayan alan "?" kalır."""
    sahip = (r.get("owner") or {}).get("type")
    return {
        "ad": r["full_name"],
        "link": r.get("html_url") or f"https://github.com/{r['full_name']}",
        "yildiz": r.get("stargazers_count", "?"),
        "son_itme": (r.get("pushed_at") or "?")[:10],
        "lisans": ((r.get("license") or {}).get("spdx_id")) or "yok",
        "acik_kayit": r.get("open_issues_count", "?"),
        "sahip": {"Organization": "kurum", "User": "kişi"}.get(sahip or "", "?")
        + (" · arşiv" if r.get("archived") else ""),
        "scorecard": "?",
        "kaynak": [],
    }


def bos_aday(ad, link):
    """Ölçüleri bilinmeyen (`?`) boş bir aday satırı kurar."""
    return {
        "ad": ad,
        "link": link,
        "yildiz": "?",
        "son_itme": "?",
        "lisans": "?",
        "acik_kayit": "?",
        "sahip": "?",
        "scorecard": "?",
        "kaynak": [],
    }


def github_ara(sorgu):
    """GitHub repo aramasından adayları getirir."""
    veri = json_oku(github("search/repositories", {"q": sorgu, "per_page": GITHUB_AZAMI}))
    return [aday_repodan(r) for r in veri.get("items", [])]


def kelimeler(sorgu):
    """Sorgunun üç harf ve üstü kelimeleri; yoksa sorgunun kendisi."""
    return [k for k in re.findall(r"\w+", sorgu.lower()) if len(k) >= 3] or [sorgu.lower().strip()]


def gecen(sozler, metin):
    """Metinde sözcük başında geçen sorgu sözcüğü sayısı (hooks'ta hook geçer, qr-code'da code geçer)."""
    return sum(bool(re.search(rf"\b{re.escape(s)}", metin.lower())) for s in sozler)


def liste_ara(metin, sorgu):
    """Awesome README'sinde başlığında sorgu sözcüğü geçen satırlar; en çok sözcük eşleşen önce."""
    sozler, bulunan = kelimeler(sorgu), []
    esik = (len(sozler) + 1) // 2  # sözcüklerin en az yarısı başlıkta ya da açıklamada
    for satir in metin.splitlines():
        m = LISTE_SATIRI.match(satir)
        if not m or m.group(1).startswith("!"):
            continue
        baslik, link = m.group(1), m.group(2)
        basliktaki, toplam = gecen(sozler, baslik), gecen(sozler, f"{baslik} {m.group(3)}")
        if basliktaki and toplam >= esik:
            bulunan.append((basliktaki * 2 + toplam, baslik, link))
    bulunan.sort(key=lambda b: -b[0])
    return [aday_linkten(baslik, link) for _, baslik, link in bulunan[:LISTE_AZAMI]]


def aday_linkten(baslik, link):
    """Bağlantı GitHub reposuysa repo adayı, değilse başlıklı boş aday kurar."""
    m = GITHUB_LINKI.fullmatch(link)
    return bos_aday(m.group(1), f"https://github.com/{m.group(1)}") if m else bos_aday(baslik, link)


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
        veri = json_oku(getir("https://api.deps.dev/v3/projects/" + urllib.parse.quote(f"github.com/{repo}", safe="")))
    except Taranamadi as hata:
        if "404" in str(hata):
            return "yok"
        raise
    puan = (veri.get("scorecard") or {}).get("overallScore")
    return "yok" if puan is None else str(puan)


def kaynaklari_sec(veri, kol=None):
    """Veri tabanından once-var-mi'nin yokladıkları (`tarama` alanı olanlar): alanı genel olanlar + `--kol` verildiyse o kolunkiler."""
    secilen = []
    for k in veri["kaynak"]:
        alan = set(k["alan"] if isinstance(k["alan"], list) else [k["alan"]])
        if k.get("tarama") and {"genel", kol} & alan:
            secilen.append(k)
    return secilen


def kayitta_ara(veri, sorgu):
    """Önce kendi veri tabanımız: adı, url'si ya da ne_icin'i sorguyla eşleşen kayıt ve elenenler."""
    sozler = kelimeler(sorgu)
    esik = (len(sozler) + 1) // 2
    bulunan = []
    for e in veri["kaynak"] + veri.get("elenen", []):
        aciklama = e.get("ne_icin") or e.get("neden", "")
        if gecen(sozler, " ".join((e["ad"].replace("-", " "), e["url"].replace("-", " "), aciklama))) >= esik:
            bulunan.append((e.get("durum") or "elendi", e["ad"], e["url"], aciklama))
    return bulunan


def ekle(adaylar, yeni, kaynak):
    """Aynı repo (büyük-küçük harf duyarsız) tek satırdır; kaynak listesi birleşir, bilinen değer "?"nin yerine geçer."""
    for a in yeni:
        var = adaylar.setdefault(a["ad"].lower(), a)
        for alan, deger in a.items():
            if var.get(alan) == "?" and deger != "?":
                var[alan] = deger
        etiket = f"{kaynak} ({a['hn']})" if "hn" in a else kaynak
        if etiket not in var["kaynak"]:
            var["kaynak"].append(etiket)


def tara(sorgu, kol=None):
    """Önce veri tabanına, sonra dışarıya bakar; {aranan, kayitta, bakilan_kaynaklar, taranamadi, adaylar} döndürür."""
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
                ekle(
                    adaylar, liste_ara(github(f"repos/{kaynaklar.repo_adi(k['url'])}/readme", ham=True), sorgu), k["ad"]
                )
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
        adaylar.values(), key=lambda a: (-len(a["kaynak"]), -(a["yildiz"] if isinstance(a["yildiz"], int) else -1))
    )
    return {
        "aranan": sorgu,
        "kayitta": kayitta_ara(veri, sorgu),
        "bakilan_kaynaklar": bakilan,
        "taranamadi": taranamadi,
        "adaylar": sirali,
    }


def zenginlestir(adaylar, taranamadi):
    """Listeden ya da HN'den gelen GitHub reposunun yıldız, itme, lisans ve açık kaydını repo uç noktasından doldurur."""
    eksik = [a for a in adaylar.values() if a["yildiz"] == "?" and REPO_ADI.fullmatch(a["ad"])][:ZENGIN_AZAMI]
    for a in eksik:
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
    satirlar += [f"- {d}: [{ad}]({url}) {hucre(n)}" for d, ad, url, n in sonuc["kayitta"]] or ["- eşleşen kayıt yok"]
    satirlar += ["", "| " + " | ".join(SUTUNLAR) + " |", "|" + "---|" * len(SUTUNLAR)]
    for a in sonuc["adaylar"]:
        degerler = (
            f"[{a['ad']}]({a['link']})",
            a["yildiz"],
            a["son_itme"],
            a["lisans"],
            a["acik_kayit"],
            a["sahip"],
            a["scorecard"],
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
    """Kendi yazdığımız parçanın saklı sorguları (`kaynaklar.toml` `[[yazilan]]`; I-366: daha iyisi çıktı mı)."""
    for y in kaynaklar.yukle().get("yazilan", []):
        if y["ad"] == ad:
            return y["aranan"]
    raise SystemExit(f"once-var-mi: kaynaklar.toml'da böyle yazılan parça yok: {ad}")


def main(argv=None):
    """Komut satırı girişi: `omurga once-var-mi`."""
    ayr = argparse.ArgumentParser(prog="omurga once-var-mi", description="Yazmadan önce hazır araç ara (modelsiz).")
    ayr.add_argument("sorgu", nargs="?")
    ayr.add_argument("--kol", help="kolun awesome listelerini de ekle (kaynaklar.toml'daki kol adı)")
    ayr.add_argument("--yazilan", help="kendi yazdığımız parça: saklı sorgularıyla daha iyisi çıktı mı yokla")
    ayr.add_argument("--json", action="store_true", help="brifin hazir_arac alanına uygun JSON")
    arg = ayr.parse_args(argv)
    if bool(arg.yazilan) == bool(arg.sorgu and arg.sorgu.strip()):
        ayr.error("ya sorgu ya --yazilan ver (ikisi birden değil)")
    sonuclar = [tara(s, arg.kol) for s in (yazilan_sorgulari(arg.yazilan) if arg.yazilan else [arg.sorgu])]
    if arg.json:
        print(json.dumps(sonuclar if arg.yazilan else sonuclar[0], ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(tablo(s) for s in sonuclar))
    if not all(s["bakilan_kaynaklar"] for s in sonuclar):
        sys.exit("once-var-mi: hiçbir kaynak taranamadı; sonuç yok sayılır")


if __name__ == "__main__":
    main()
