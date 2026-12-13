"""Kaynak veri tabanı (`omurga/kaynaklar.toml`; I-361): yükleme, şema denetimi, kayıt eşleme ve
bakım vadesi. `uv run python -m omurga kaynak vade [--bugun YYYY-AA-GG] [--alan BIRIM]`: bakış
sıklığı dolan kayıtları listeler (keşif işinin girdisi); kendi yazdığımız parçalar (`[[yazilan]]`,
I-366) da "daha iyisi çıktı mı" diye listelenir (omurga kolunun işidir)."""

import argparse
import datetime as dt
import re

from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.surec import KOK

YOL = "omurga/kaynaklar.toml"
TURLER = {"liste", "repo", "haber", "makale", "arac", "veri-seti"}
DURUMLAR = {"kullaniliyor", "dene", "parcasini-al", "oku", "izle"}
SIKLIK = {"haftalik": 7, "aylik": 30, "ceyreklik": 91, "yok": None}
TARAMA = {"github-arama", "hn", "depsdev", "awesome"}
ALANLAR = (
    "ad",
    "url",
    "tur",
    "alan",
    "durum",
    "ne_icin",
    "referans",
    "son_bakis",
    "bakis_sikligi",
    "lisans",
    "dogrulandi",
)
ISTEGE_BAGLI = ("tarama",)
ELENEN_ALANLARI = ("ad", "url", "neden", "tarih")
YAZILAN_ALANLARI = ("ad", "yol", "neden", "aranan", "son_bakis", "bakis_sikligi")
BIRIMLER = {
    "genel",
    "omurga",
    "tezgahhane",
    "hane",
    "teftis",
    "ogrenim",
    "yasam",
    "oyun",
    "video",
    "uygulama-web",
    "arastirma",
    "arge",
}
URL = re.compile(r"https://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(/\S*)?")
GITHUB_REPO = re.compile(r"https://github\.com/((?!.*\.\.)[\w.-]+/[\w.-]+?)(?:\.git)?/?")


def yukle():
    """Kaynak veri tabanını (kaynaklar.toml) okur."""
    return toml_oku(YOL)


def _tarih_mi(metin):
    try:
        dt.date.fromisoformat(metin)
        return True
    except ValueError:
        return False


def _referans_var(yol):
    hedef = (KOK / yol).resolve()
    return not yol.startswith("/") and hedef.is_relative_to(KOK) and hedef.is_file()


def _birimler(k):
    return k["alan"] if isinstance(k["alan"], list) else [k["alan"]]


def _bicim_sorunlari(k):
    """Alan adları tam ve türleri doğru mu; değil ise değer denetimine geçilmez."""
    s = [f"eksik alan {a}" for a in ALANLAR if a not in k]
    s += [f"bilinmeyen alan {a}" for a in k if a not in ALANLAR + ISTEGE_BAGLI]
    if s:
        return s
    metinler = all(isinstance(k[a], str) for a in ALANLAR if a not in ("alan", "dogrulandi"))
    if not metinler or not isinstance(k["dogrulandi"], bool):
        return ["alan türü yanlış (metin ya da dogrulandi için true/false)"]
    return []


def _kayit_sorunlari(k):
    if s := _bicim_sorunlari(k):
        return s
    alan = _birimler(k)
    if not k["ad"].strip() or not URL.fullmatch(k["url"]):
        s.append("ad dolu ve url gerçek bir https adresi olmalı")
    if not alan or not all(a in BIRIMLER for a in alan):
        s.append(
            f"alan {k['alan']!r}: şunlardan biri ya da listesi olmalı: {
                ', '.join(sorted(BIRIMLER))
            }"
        )
    for alan_adi, izinli in (("tur", TURLER), ("durum", DURUMLAR), ("bakis_sikligi", SIKLIK)):
        if k[alan_adi] not in izinli:
            s.append(f"{alan_adi} = {k[alan_adi]!r} izinli değil")
    if k.get("tarama") is not None and k["tarama"] not in TARAMA:
        s.append(f"tarama = {k['tarama']!r} izinli değil")
    if k.get("tarama") == "awesome" and not repo_adi(k["url"]):
        s.append("awesome taraması GitHub repo url'si ister")
    if k["referans"] and not _referans_var(k["referans"]):
        s.append(f"referans repo içinde bir dosya olmalı: {k['referans']}")
    if k["son_bakis"] and not _tarih_mi(k["son_bakis"]):
        s.append("son_bakis YYYY-AA-GG olmalı")
    return s


def _elenen_sorunlari(e):
    if set(e) != set(ELENEN_ALANLARI) or not all(isinstance(e[a], str) for a in ELENEN_ALANLARI):
        return [f"alanlar tam {', '.join(ELENEN_ALANLARI)} ve metin olmalı"]
    s = [] if e["ad"].strip() and e["neden"].strip() else ["ad ve neden dolu olmalı"]
    if e["url"] and not URL.fullmatch(e["url"]):
        s.append("url gerçek bir https adresi olmalı")
    return s + ([] if _tarih_mi(e["tarih"]) else ["tarih YYYY-AA-GG olmalı"])


def _yazilan_sorunlari(y):
    """Kendi yazdığımız parça: saklı sorgu (`aranan`) dolu, dönemsel bakışı var, yolu repoda (boşsa
    henüz yazılıyor)."""
    if set(y) != set(YAZILAN_ALANLARI):
        return [f"alanlar tam {', '.join(YAZILAN_ALANLARI)} olmalı"]
    aranan = y["aranan"]
    if (
        not isinstance(aranan, list)
        or not aranan
        or not all(isinstance(a, str) and a.strip() for a in aranan)
    ):
        return ["aranan dolu bir sorgu listesi olmalı"]
    if not all(isinstance(y[a], str) for a in YAZILAN_ALANLARI if a != "aranan"):
        return ["aranan dışındaki alanlar metin olmalı"]
    s = [] if y["ad"].strip() and y["neden"].strip() else ["ad ve neden dolu olmalı"]
    if y["yol"] and not _referans_var(y["yol"]):
        s.append(f"yol repo içinde bir dosya olmalı: {y['yol']}")
    if SIKLIK.get(y["bakis_sikligi"]) is None:
        s.append(
            "bakis_sikligi haftalik, aylik ya da ceyreklik olmalı (yazılan parçaya dönemsel "
            "bakılır)"
        )
    return s + (
        [] if not y["son_bakis"] or _tarih_mi(y["son_bakis"]) else ["son_bakis YYYY-AA-GG olmalı"]
    )


def anahtar(url):
    """Eşleme ve yineleme anahtarı: GitHub reposu için `sahip/ad` (küçük harf, `.git` ve son `/`
    yok), öteki için url."""
    repo = repo_adi(url)
    return repo.lower() if repo else url.lower().rstrip("/")


def sorunlar(veri):
    """Bütün veri tabanının şema sorunları ("ad: sorun"); boşsa geçer. Yinelenen ad ya da adres de
    sorundur."""
    hatalar, gorulen = [], set()
    for k in veri.get("kaynak", []):
        hatalar += [f"{k.get('ad', '?')}: {s}" for s in _kayit_sorunlari(k)]
    for e in veri.get("elenen", []):
        hatalar += [f"elenen {e.get('ad', '?')}: {s}" for s in _elenen_sorunlari(e)]
    for y in veri.get("yazilan", []):
        hatalar += [f"yazilan {y.get('ad', '?')}: {s}" for s in _yazilan_sorunlari(y)]
    for k in veri.get("kaynak", []) + veri.get("elenen", []) + veri.get("yazilan", []):
        anahtarlar = {str(k.get("ad", "")).lower(), anahtar(str(k.get("url", "")))} - {""}
        hatalar += [f"yineleniyor: {a}" for a in sorted(anahtarlar & gorulen)]
        gorulen |= anahtarlar
    return hatalar


def repo_adi(url):
    """GitHub repo adresinden `sahip/ad` adını verir; GitHub değilse None."""
    m = GITHUB_REPO.fullmatch(url)
    return m.group(1) if m else None


def kayit_durumu(veri):
    """{anahtar: "kayıtta: <durum>" | "elendi: <neden>"} (GitHub reposu ve öteki adresler);
    once-var-mi adayları buna göre işaretler."""
    durum = {anahtar(k["url"]): f"kayıtta: {k['durum']}" for k in veri.get("kaynak", [])}
    durum |= {
        anahtar(e["url"]): f"elendi: {e['neden']}" for e in veri.get("elenen", []) if e["url"]
    }
    durum |= {e["ad"].lower(): f"elendi: {e['neden']}" for e in veri.get("elenen", [])}
    return durum


def vadesi_gelenler(veri, bugun, alan=None):
    """Bakış sıklığı dolan (ya da hiç bakılmamış) kayıtlar; en eski önce. `alan` verilmişse yalnız
    birimlerinde o alan ya da "genel" olanlar kalır. Kendi yazdığımız parçalar (`yazilan`)
    omurganındır: `alan` boş ya da omurga iken eklenir."""
    adaylar = [
        k for k in veri.get("kaynak", []) if alan is None or {alan, "genel"} & set(_birimler(k))
    ]
    if alan in (None, "omurga"):
        adaylar += veri.get("yazilan", [])
    gelen = []
    for k in adaylar:
        gun = SIKLIK.get(k["bakis_sikligi"])
        son = dt.date.fromisoformat(k["son_bakis"]) if k["son_bakis"] else dt.date.min
        if gun is not None and (bugun - son).days >= gun:
            gelen.append((son, k))
    return [k for _, k in sorted(gelen, key=lambda g: g[0])]


def main(argv=None):
    """Komut satırı girişi: `omurga kaynak`."""
    ayr = argparse.ArgumentParser(prog="omurga kaynak", description="Kaynak veri tabanı")
    ayr.add_argument("eylem", choices=["vade", "denetle"])
    # yerel gün, saat dilimi açık
    ayr.add_argument(
        "--bugun", type=dt.date.fromisoformat, default=dt.datetime.now().astimezone().date()
    )
    ayr.add_argument("--alan", choices=sorted(BIRIMLER), default=None)
    arg = ayr.parse_args(argv)
    veri = yukle()
    if arg.eylem == "denetle":
        hatalar = sorunlar(veri)
        print(
            "\n".join(hatalar)
            or f"kaynaklar: {len(veri['kaynak'])} kayıt, {len(veri.get('elenen', []))} elenen, "
            f"{len(veri.get('yazilan', []))} yazılan, sorun yok"
        )
        raise SystemExit(1 if hatalar else 0)
    for k in vadesi_gelenler(veri, arg.bugun, arg.alan):
        nerede = (
            k.get("url")
            or f"yazılan ({k['yol'] or 'yazılıyor'}): uv run python -m omurga once-var-mi "
            f"--yazilan {k['ad']}"
        )
        print(f"{k['ad']}\t{k['bakis_sikligi']}\tson bakış {k['son_bakis'] or 'hiç'}\t{nerede}")
