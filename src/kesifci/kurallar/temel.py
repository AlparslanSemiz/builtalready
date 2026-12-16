"""Keşif hattının saf kuralları (`omurga once-var-mi`): kaynak cevabından aday satırı (GitHub,
awesome, npm, crates.io, ecosyste.ms) ve tekilleştirme. G/Ç yok; ağ
`omurga/kesif/kaynaklari.py`, sıralama `siralama.py`, ölçüm `olcum.py`."""

import re
import unicodedata
from collections.abc import Callable, Iterable
from typing import Any, TypeGuard

Aday = dict[str, Any]  # kaynaklara göre değişen alanlı aday satırı (JSON benzeri)
DepoCoz = Callable[[object], str | None]  # adres → GitHub `sahip/ad` (G/Ç katmanından verilir)
LISTE_AZAMI = 6
ACIKLAMA_AZAMI = (
    350  # GitHub depo açıklamasının üst sınırı; başka kaynağın anlatımı da en çok bu kadar
)
# depo adı: `..` yok, sahip `.` ile başlamaz, ad tek `.` değil (API yolu dışına çıkılmaz)
REPO_ADI = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")
GITHUB_LINKI = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
LISTE_SATIRI = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")
# Unicode kategorisi: denetim (Cc: C0, C1; ESC, CSI, OSC) ve biçim (Cf: sıfır genişlik, yön
# değiştirme ve yalıtma, BOM, yumuşak tire, Arap harf işareti): görünmez metin ve yön oyunu çıktıya
# geçmez (`temizle`). ZWNJ ve ZWJ yalnız iki yanı `YAN_KATEGORI` iken kalır
SILINEN_KATEGORI, BIRLESTIRICI = frozenset({"Cc", "Cf"}), frozenset({"\u200c", "\u200d"})
SERBEST = re.compile(r"[\\|\[\]()<>`]")  # serbest metinde Markdown ve HTML işareti
ADRES_KODU = str.maketrans({k: f"%{ord(k):02X}" for k in " ()<>[]`|\\"})
YAN_KATEGORI = ("L", "M", "So", "Sk")  # harf, işaret (VS16 dahil), emoji ve ten rengi (önek)
OLCULER = (  # tablo sütunları; bilinmezse "?" (kalite notu boş olabilir)
    "yildiz",
    "son_itme",
    "son_surum",
    "lisans",
    "kullanim",
    "acik_kayit",
    "sahip",
    "scorecard",
)


def depo_mu(ad: object) -> TypeGuard[str]:
    """`ad` GitHub API yoluna girebilecek bir `sahip/ad` mı (`REPO_ADI`)."""
    return isinstance(ad, str) and bool(REPO_ADI.fullmatch(ad))


def aday_repodan(r: dict[str, Any]) -> Aday:
    """GitHub repo nesnesinden aday satırı; olmayan alan "?" kalır. Biçim dışı `full_name` (ör.
    `..` taşıyan) aday olmaz: `ValueError` (depo adının API yoluna giden tek kapısı)."""
    if not depo_mu(ad := r.get("full_name")):
        raise ValueError("depo adı biçim dışı")
    sahip = _tip(r.get("owner"), dict, {}).get("type")
    link, konular = r.get("html_url"), _tip(r.get("topics"), list, [])
    konular = [k for k in konular if isinstance(k, str)]
    aciklama = _tip(r.get("description"), str, "")
    yildiz = r.get("stargazers_count")
    return {
        "ad": ad,
        "link": link if str(link).startswith("https://github.com/") else f"https://github.com/{ad}",
        "yildiz": yildiz if isinstance(yildiz, int) and not isinstance(yildiz, bool) else "?",
        "son_itme": (_tip(r.get("pushed_at"), str, "") or "?")[:10],
        "lisans": _tip(_tip(r.get("license"), dict, {}).get("spdx_id"), str, "") or "yok",
        "acik_kayit": _tip(r.get("open_issues_count"), int, "?"),
        "sahip": {"Organization": "kurum", "User": "kişi"}.get(str(sahip), "?")
        + (" · arşiv" if r.get("archived") else ""),
        "scorecard": "?",
        "son_surum": "?",
        "kullanim": "?",
        "kaynak": [],
        "dil": _tip(r.get("language"), str, ""),
        "arsiv": bool(r.get("archived")),
        "metin": " ".join([ad, aciklama, *konular]),
        "konular": konular,
        "aciklama": aciklama or "?",
    }


def _tip(deger: object, tur: type, yoksa: Any) -> Any:  # JSON alanı: türü tutmazsa `yoksa`
    return deger if isinstance(deger, tur) else yoksa


def repo_listesi(bulunan: object) -> tuple[list[tuple[int, Aday]], int]:
    """GitHub sayfasındaki depo nesneleri: (özgün sırası, aday) ve biçim dışı öğe sayısı; bozuk
    öğe yalnız kendini düşürür (sonrakiler kalır). Liste değilse `TypeError`."""
    if not isinstance(bulunan, list):
        raise TypeError("öğe listesi değil")
    iyi, bozuk = [], 0
    for sira, r in enumerate(bulunan, 1):
        try:
            iyi.append((sira, aday_repodan(r)))
        except (ValueError, AttributeError, TypeError):
            bozuk += 1
    return iyi, bozuk


def readme_girisi(metin: str, azami: int = 400) -> str:
    """README'nin ilk düz metni (HTML, resim, rozet, kod bloğu ve bağlantı adresi atılır). Girdi
    güvenilmez: önce kesilir, kalıplar sınırlı niceleyicilidir (kapanmayan dizi karesel olmaz)."""
    metin = metin[: azami * 20]
    resim = r"!\[[^\[\]\n]{0,300}\]\([^()\s]{0,500}\)"
    metin = re.sub(
        rf"```[^`]{{0,2000}}```|<!--[^>]{{0,500}}-->|<[^<>]{{0,500}}>|{resim}", " ", metin
    )
    metin = re.sub(r"\[([^\[\]\n]{0,300})\]\([^()\s]{0,500}\)", r"\1", metin)
    return " ".join(re.sub(r"[#*_`>|!]", " ", metin).split())[:azami]


def bos_aday(ad: str, link: str) -> Aday:
    """Ölçüleri bilinmeyen (`?`) boş bir aday satırı kurar."""
    return {"ad": ad, "link": link, **dict.fromkeys(OLCULER, "?"), "kaynak": []}


def aday_linkten(baslik: str, link: str) -> Aday:
    """Bağlantı GitHub reposuysa (geçerli depo adıyla) repo adayı, değilse başlıklı boş aday."""
    m = GITHUB_LINKI.fullmatch(link)
    if m and REPO_ADI.fullmatch(m.group(1)):
        return bos_aday(m.group(1), f"https://github.com/{m.group(1)}")
    return bos_aday(baslik, link)


def _yan_uygun(metin: str, sira: int) -> bool:
    return 0 <= sira < len(metin) and unicodedata.category(metin[sira]).startswith(YAN_KATEGORI)


def temizle(metin: object) -> str:
    """Dış metin çıktıya gitmeden (tek ortak süzgeç: tablo, JSON, sınav raporu, hata ve stderr
    satırı): satır sonu ve sekme boşluk olur, kategorisi `SILINEN_KATEGORI` olan öteki karakterler
    atılır (terminal kaçış dizisi, ör. OSC 52 pano yazması, ve görünmez biçim karakteri
    basılamaz). İstisna yalnız ZWNJ ve ZWJ: iki yanı (özgün metinde) harf, işaret ya da emoji ise
    kalır (aile emojisi, Farsça yazım); başka her yerde atılır (güvenlik önce)."""
    duz = re.sub(r"[\t\n\r]", " ", str(metin))
    if duz.isascii() and duz.isprintable():
        return duz
    return "".join(
        k
        for i, k in enumerate(duz)
        if unicodedata.category(k) not in SILINEN_KATEGORI
        or (k in BIRLESTIRICI and _yan_uygun(duz, i - 1) and _yan_uygun(duz, i + 1))
    )


def hucre(metin: object) -> str:
    """Markdown tablo hücresi ya da satırı: `temizle`, `|` kaçışlı."""
    return temizle(metin).replace("|", "\\|")


def serbest(metin: object) -> str:
    """Serbest metin hücresi (dış kaynağın adı, açıklaması, bölüm adı): `temizle`; `|`, ters bölü,
    `[ ] ( ) < >` ve ters tırnak kaçışlı: hücre bağlantı, görsel, HTML ya da kod olamaz (`hucre`
    yapılı metinde, ör. hüküm satırı, ayraçları olduğu gibi bırakır)."""
    return SERBEST.sub(r"\\\g<0>", temizle(metin))


def adres_hucresi(adres: object) -> str:
    """Markdown bağlantısının hedefi: `temizle`; bağlantıyı kıran karakterler yüzde kodlu."""
    return temizle(adres).translate(ADRES_KODU)


def temiz_veri(veri: Any) -> Any:  # JSON benzeri veri (sözlük, liste, sayı, metin)
    """JSON çıktısı: iç içe her metin (anahtar dahil) `temizle`'den geçer; öteki değer aynen."""
    if isinstance(veri, str):
        return temizle(veri)
    if isinstance(veri, dict):
        return {temizle(k): temiz_veri(v) for k, v in veri.items()}
    if isinstance(veri, list | tuple):
        return [temiz_veri(v) for v in veri]
    return veri


def kucuk(metin: str) -> str:
    """Arama için küçük harf: Türkçe büyük İ (U+0130) düz i olur. Python `lower` ona birleşik nokta
    (U+0307) ekler ve sözcük kalıbı onu ayırır ('İzmir' 'zmir' olurdu); nokta atılır. I → ı
    eşlemesi yapılmaz (İngilizce sorgu bozulurdu)."""
    return metin.lower().replace("\u0307", "")


def kelimeler(sorgu: str) -> list[str]:
    """Sorgunun üç harf ve üstü kelimeleri, tekil ve sırası korunmuş; yoksa sorgunun kendisi."""
    sozler = [k for k in re.findall(r"\w+", kucuk(sorgu)) if len(k) >= 3]
    return list(dict.fromkeys(sozler)) or [kucuk(sorgu).strip()]


EK = re.compile(r"(?:ies|es|s|y|ing|ers|er)$")  # kaba kök: vulnerability ~ vulnerabilities
KOK_AZ = 4  # daha kısa kök yanlış eşler: string → str (streaming), water → wat (watch)


def kok(soz: str) -> str:
    """Sözcüğün kaba kökü: merges → merg. Kök en az `KOK_AZ` harf (y düşünce beş: proxy →
    prox proximity'yi eşlerdi); ss, us, is sonu çoğul değildir (class → clas clash'i eşlerdi)."""
    m = EK.search(soz)
    if not m or soz.endswith(("ss", "us", "is")):
        return soz
    kalan = len(soz) - len(m.group())
    return soz[: m.start()] if kalan >= KOK_AZ + (m.group() == "y") else soz


def gecen(sozler: Iterable[str], metin: str) -> int:
    """Metinde sözcük başında geçen sorgu sözcüğü (kökü) sayısı: hooks'ta hook, qr-code'da code,
    vulnerabilities'te vulnerability geçer."""
    return sum(bool(re.search(rf"\b{re.escape(kok(s))}", kucuk(metin))) for s in sozler)


def liste_ara(metin: str, sorgu: str) -> list[Aday]:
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
            bulunan.append((basliktaki * 2 + toplam, baslik, link, m.group(3)))
    bulunan.sort(key=lambda b: -b[0])
    return [
        aday_linkten(baslik, link) | {"aciklama": aciklama.strip(" -–—:") or "?"}
        for _, baslik, link, aciklama in bulunan[:LISTE_AZAMI]
    ]


def paket_adayi(
    ad: str, aciklama: str | None, depo: str | None, kayit_indirme: tuple[str, int | None]
) -> Aday:
    """Paket kaydından aday: `depo` (çözülmüş GitHub `sahip/ad`) varsa depo adıyla (öteki
    kaynaklarla birleşir), yoksa paket adı ve kayıt sayfasıyla; `kayit_indirme` (kayıt sayfası,
    aylık indirme)."""
    kayit, indirme_ay = kayit_indirme
    gecerli = depo if depo and REPO_ADI.fullmatch(depo) else None
    aday = bos_aday(gecerli, f"https://github.com/{gecerli}") if gecerli else bos_aday(ad, kayit)
    return aday | {
        "metin": f"{ad} {aciklama or ''}",
        "indirme_ay": indirme_ay,
        "aciklama": aciklama or "?",
    }


def npm_adayi(o: dict[str, Any], depo_coz: DepoCoz) -> Aday:
    """npm arama nesnesinden aday (aylık indirme `downloads.monthly`); depo adresini `depo_coz`
    çözer (gerçek host denetimi G/Ç katmanında: `kaynaklar.github_deposu`)."""
    p = o["package"]
    kayit = f"https://www.npmjs.com/package/{p['name']}"
    depo = depo_coz((p.get("links") or {}).get("repository"))
    aylik = (o.get("downloads") or {}).get("monthly")
    return paket_adayi(p["name"], p.get("description"), depo, (kayit, aylik)) | {"eko": "npm"}


def crate_adayi(c: dict[str, Any], depo_coz: DepoCoz) -> Aday:
    """crates.io arama nesnesinden aday (son 90 gün indirmesinin aylığı; depo `depo_coz`)."""
    kayit = f"https://crates.io/crates/{c['name']}"
    aylik = (c.get("recent_downloads") or 0) // 3
    depo = depo_coz(c.get("repository"))
    aday = paket_adayi(c["name"], c.get("description"), depo, (kayit, aylik))
    return aday | {"eko": "cargo"}


def _en_cok(paketler: list[dict[str, Any]], alan: str) -> int | None:
    """Paketlerdeki en büyük sayı; hiçbiri vermiyorsa None (bilinmiyor: Go ikilisi indirme
    sayısı vermez; sıfır sanılmasın)."""
    sayilar = [p[alan] for p in paketler if isinstance(p.get(alan), int)]
    return max(sayilar) if sayilar else None


def _sayi_metni(sayi: int | None) -> str:
    return "?" if sayi is None else f"{sayi:,}".replace(",", ".")


def paket_ozeti(paketler: list[dict[str, Any]]) -> dict[str, Any]:
    """ecosyste.ms paket kayıtlarından (aynı depo, bir ekosistem) son sürüm tarihi, en çok aylık
    indirme ve bağımlı depo sayısı (bilinmeyen "?"), paket kaydındaki lisans (`paket_lisans`,
    yalnız gösterim); boşsa boş sözlük."""
    if not paketler:
        return {}
    tarihler = [p["latest_release_published_at"] or "" for p in paketler]
    indirme, bagimli = _en_cok(paketler, "downloads"), _en_cok(paketler, "dependent_repos_count")
    lisanslar = paketler[0].get("normalized_licenses") or []
    kullanim = f"{_sayi_metni(indirme)}/ay · {_sayi_metni(bagimli)} bağımlı"
    return {
        "son_surum": max(tarihler)[:10] or "?",
        "indirme_ay": indirme,
        "bagimli": bagimli,
        "kullanim": "?" if indirme is None and bagimli is None else kullanim,
    } | ({"paket_lisans": " OR ".join(map(str, lisanslar))} if lisanslar else {})


def _birlestir(var: Aday, a: Aday) -> None:
    """Başka kaynağın anlatımı metne eklenir (ilgi: "tmux source code" + "Terminal multiplexer"),
    paket yöneticisi listeleri birleşir."""
    if a.get("metin") and a["metin"] not in (var.get("metin") or ""):
        var["metin"] = f"{var.get('metin') or ''} {a['metin']}".strip()
    for paket in a.get("paketli", []):
        if paket not in var.setdefault("paketli", []):
            var["paketli"].append(paket)


def doldur(var: Aday, a: Aday) -> None:
    """Bilinen değer "?"nin ya da None'un yerini alır (aynı adayın başka kaynaktaki satırından)."""
    for alan, deger in a.items():
        if var.get(alan, "?") in ("?", None) and deger not in ("?", None):
            var[alan] = deger


def ekle(adaylar: dict[str, Aday], yeni: Iterable[Aday], kaynak: str) -> None:
    """Aynı repo (harf duyarsız) tek satır; kaynaklar birleşir, bilinen değer "?"nin yerini alır,
    metin ve paket listesi birleşir."""
    for a in yeni:
        var = adaylar.setdefault(a["ad"].lower(), a)
        if var is not a and "rrf" in a:
            var["rrf"] = var.get("rrf", 0.0) + a["rrf"]  # kaynak sıraları toplanır
        doldur(var, a)
        if var is not a:
            _birlestir(var, a)
        etiket = f"{kaynak} ({a['hn']})" if "hn" in a else kaynak
        if etiket not in var["kaynak"]:
            var["kaynak"].append(etiket)
