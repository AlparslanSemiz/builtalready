"""Kaynak veri tabanı (`omurga/kaynaklar.toml`; I-361): yükleme, şema denetimi, kayıt eşleme ve bakım vadesi.
`uv run python -m omurga kaynak vade [--bugun YYYY-AA-GG]`: bakış sıklığı dolan kayıtları listeler (keşif işinin girdisi)."""
import argparse, datetime as dt, re

from omurga.gh import KOK, toml_oku

YOL = "omurga/kaynaklar.toml"
TURLER = {"liste", "repo", "haber", "makale", "arac", "veri-seti"}
DURUMLAR = {"kullaniliyor", "dene", "parcasini-al", "oku", "izle"}
SIKLIK = {"haftalik": 7, "aylik": 30, "ceyreklik": 91, "yok": None}
TARAMA = {"github-arama", "hn", "depsdev", "awesome"}
ALANLAR = ("ad", "url", "tur", "alan", "durum", "ne_icin", "referans", "son_bakis", "bakis_sikligi", "lisans", "dogrulandi")
GITHUB_REPO = re.compile(r"https://github\.com/((?!.*\.\.)[\w.-]+/[\w.-]+)")


def yukle():
    return toml_oku(YOL)


def _kayit_sorunlari(k):
    s = [f"eksik alan {a}" for a in ALANLAR if a not in k]
    if s:
        return s
    if not all(isinstance(k[a], str) for a in ALANLAR if a not in ("alan", "dogrulandi")) or not isinstance(k["dogrulandi"], bool):
        return ["alan türü yanlış (metin ya da dogrulandi için true/false)"]
    alan = k["alan"] if isinstance(k["alan"], list) else [k["alan"]]
    if not k["ad"].strip() or not k["url"].startswith("https://") or not all(isinstance(a, str) and a for a in alan):
        s.append("ad, https url ve alan dolu olmalı")
    for alan_adi, izinli in (("tur", TURLER), ("durum", DURUMLAR), ("bakis_sikligi", SIKLIK)):
        if k[alan_adi] not in izinli:
            s.append(f"{alan_adi} = {k[alan_adi]!r} izinli değil")
    if k.get("tarama") is not None and k["tarama"] not in TARAMA:
        s.append(f"tarama = {k['tarama']!r} izinli değil")
    if k.get("tarama") == "awesome" and not GITHUB_REPO.fullmatch(k["url"]):
        s.append("awesome taraması GitHub repo url'si ister")
    if k["referans"] and not (KOK / k["referans"]).is_file():
        s.append(f"referans dosyası yok: {k['referans']}")
    if k["son_bakis"]:
        try:
            dt.date.fromisoformat(k["son_bakis"])
        except ValueError:
            s.append("son_bakis YYYY-AA-GG olmalı")
    return s


def sorunlar(veri):
    """Bütün veri tabanının şema sorunları ("ad: sorun"); boşsa geçer. Yinelenen ad ya da url de sorundur."""
    hatalar, gorulen = [], {}
    for k in veri.get("kaynak", []):
        hatalar += [f"{k.get('ad', '?')}: {s}" for s in _kayit_sorunlari(k)]
    for e in veri.get("elenen", []):
        if not all(isinstance(e.get(a), str) for a in ("ad", "url", "neden", "tarih")) or not e["ad"] or not e["neden"]:
            hatalar.append(f"elenen {e.get('ad', '?')}: ad, url, neden, tarih metin olmalı; ad ve neden dolu")
    for k in veri.get("kaynak", []) + veri.get("elenen", []):
        for anahtar in (k.get("ad", "").lower(), k.get("url", "").lower().rstrip("/")):
            if anahtar and anahtar in gorulen:
                hatalar.append(f"yineleniyor: {anahtar}")
            gorulen[anahtar] = True
    return hatalar


def repo_adi(url):
    m = GITHUB_REPO.fullmatch(url.rstrip("/"))
    return m.group(1) if m else None


def kayit_durumu(veri):
    """{repo adı (küçük harf): "kayıtta: <durum>" | "elendi: <neden>"}; once-var-mi adayları buna göre işaretler."""
    durum = {repo_adi(k["url"]).lower(): f"kayıtta: {k['durum']}" for k in veri.get("kaynak", []) if repo_adi(k["url"])}
    durum |= {repo_adi(e["url"]).lower(): f"elendi: {e['neden']}" for e in veri.get("elenen", []) if repo_adi(e["url"])}
    return durum


def vadesi_gelenler(veri, bugun):
    """Bakış sıklığı dolan (ya da hiç bakılmamış) kayıtlar; en eski önce."""
    gelen = []
    for k in veri.get("kaynak", []):
        gun = SIKLIK.get(k["bakis_sikligi"])
        if gun is None:
            continue
        son = dt.date.fromisoformat(k["son_bakis"]) if k["son_bakis"] else dt.date.min
        if (bugun - son).days >= gun:
            gelen.append((son, k))
    return [k for _, k in sorted(gelen, key=lambda g: g[0])]


def main(argv=None):
    ayr = argparse.ArgumentParser(prog="omurga kaynak", description="Kaynak veri tabanı")
    ayr.add_argument("eylem", choices=["vade", "denetle"])
    ayr.add_argument("--bugun", type=dt.date.fromisoformat, default=dt.date.today())
    arg = ayr.parse_args(argv)
    veri = yukle()
    if arg.eylem == "denetle":
        hatalar = sorunlar(veri)
        print("\n".join(hatalar) or f"kaynaklar: {len(veri['kaynak'])} kayıt, {len(veri.get('elenen', []))} elenen, sorun yok")
        raise SystemExit(1 if hatalar else 0)
    for k in vadesi_gelenler(veri, arg.bugun):
        print(f"{k['ad']}\t{k['bakis_sikligi']}\tson bakış {k['son_bakis'] or 'hiç'}\t{k['url']}")
