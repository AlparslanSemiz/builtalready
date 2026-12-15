"""Yerel katalog kaynağı: OSSInsight (PingCAP) GitHub depo dökümünden (ODC-BY; 2026-10-22'de dondu)
süzülmüş SQLite FTS5 dosyası (yıldız ≥ 50, fork değil; ad, açıklama, konular, Homebrew anlatımı).
Ağsız ve kotasızdır; açıklaması zayıf yerleşik aracı konusu ya da Homebrew anlatımıyla bulur. Dosya
depoya girmez: yolu `LONCA_KATALOG` ya da `$XDG_CACHE_HOME`/`~/.cache` altında `lonca/katalog/
katalog.db`; üretimi `omurga/kesif_katalog_kur.py`. Dosya yoksa kaynak bu makinede uygulanamaz
(soru ölçülemez olmaz). Salt okur açılır; sorgu parametrelidir, terimler FTS5 dizgesi olarak
tırnaklanır. Yıldız ve itme tarihi bayattır: yalnız canlı verisi gelmeyen adayın boş hücresine."""

import contextlib
import os
import pathlib
import sqlite3
from collections.abc import Iterable

from omurga import kesif_kaynaklari as kk
from omurga.ag import Uygulanamaz
from omurga.kurallar import kesif, kesif_sira

KATALOG_AZAMI = 10
ATIF = "OSSInsight (PingCAP), ODC-BY"
SUTUNLAR = "r.ad, r.aciklama, r.konular, r.brew, r.yildiz, r.lisans, r.dil, r.pushed_at"
SORGU = (  # bm25 × log yıldız: denemenin S2 sıralaması (alanlar eşit ağırlıkta)
    f"SELECT {SUTUNLAR}, r.arsivli FROM ara JOIN repo r ON r.id = ara.rowid "  # noqa: S608  # sabit
    "WHERE ara MATCH ? AND (? IS NULL OR lower(r.dil) = ?) "
    "ORDER BY bm25(ara) * log10(r.yildiz + 10) LIMIT ?"
)


def katalog_yolu() -> pathlib.Path:
    """Katalog dosyası: `LONCA_KATALOG` ya da kullanıcı önbelleğinde `lonca/katalog/katalog.db`."""
    if yol := os.environ.get("LONCA_KATALOG"):
        return pathlib.Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(kok) / "lonca" / "katalog" / "katalog.db"


def fts_ifadesi(kumeler: Iterable[set[str]]) -> str:
    """Terim kümelerinden FTS5 sorgusu: küme içi ve kümeler arası VEYA; her terim çift tırnaklı
    dizge (içindeki tırnak ikilenir), böylece kullanıcı terimi FTS5 işleci olamaz."""
    terimler = sorted({t for k in kumeler for t in k if t.strip()})
    return " OR ".join('"{}"'.format(t.replace('"', '""')) for t in terimler)


def _lisans(anahtar: str | None) -> str:
    """GitHub lisans anahtarı (mit, other) tablo biçimine (MIT, NOASSERTION); boşsa "yok"."""
    if not anahtar:
        return "yok"
    return "NOASSERTION" if anahtar == "other" else anahtar.upper()


def katalog_adayi(satir: tuple, sira: int) -> dict | None:
    """Katalog satırından aday. Canlı ölçüler "?" kalır (GitHub ya da zenginleştirme doldurur);
    katalogdaki bayat değerler `katalog` alanında bekler (`katalogdan_doldur`)."""
    ad, aciklama, konular, brew, yildiz, lisans, dil, itme, arsiv = satir
    if not isinstance(ad, str) or not kesif.REPO_ADI.fullmatch(ad):
        return None  # güvenilmeyen döküm satırı: depo adı değilse aday olmaz
    bayat = {"yildiz": yildiz, "son_itme": (itme or "?")[:10], "lisans": _lisans(lisans)}
    return kesif.bos_aday(ad, f"https://github.com/{ad}") | {
        "metin": " ".join(m[: kesif.ACIKLAMA_AZAMI] for m in (ad, aciklama, konular, brew) if m),
        "konular": (konular or "").split(),
        "dil": dil or "",
        "rrf": kesif_sira.rrf(sira),
        "katalog": bayat | {"arsiv": bool(arsiv)},
    }


def _oku(yol: pathlib.Path | None, sorgu: str, parametre: tuple) -> list:
    """Kataloğu salt okur açıp parametreli sorguyu koşar. Dosya yoksa ya da bozuk/eski şemalıysa
    `Uygulanamaz` (tabloda neden ve "yeniden üret"; soru ölçülemez olmaz)."""
    yol = yol or katalog_yolu()
    if not yol.is_file():
        raise Uygulanamaz(f"katalog dosyası bu makinede yok ({yol}; kur: kesif_katalog_kur)")
    try:
        adres = f"{yol.resolve().as_uri()}?mode=ro"
        with contextlib.closing(sqlite3.connect(adres, uri=True)) as baglanti:
            return baglanti.execute(sorgu, parametre).fetchall()
    except sqlite3.Error as hata:
        raise Uygulanamaz(
            f"katalog bozuk: yeniden üret (kesif_katalog_kur; {hata})"[:160]
        ) from hata


def katalog_ara(kumeler: list[set[str]], dil: str | None, yol: pathlib.Path | None = None) -> list:
    """Katalogda bm25 × log yıldız sırasıyla ilk `KATALOG_AZAMI` aday (dil süzgeciyle). Dosya yoksa
    ya da bozuksa `Uygulanamaz` (`_oku`)."""
    ifade = fts_ifadesi(kumeler)
    satirlar = _oku(yol, SORGU, (ifade or '""', dil, dil, KATALOG_AZAMI))
    if not ifade:
        return []
    adaylar = (katalog_adayi(s, n) for n, s in enumerate(satirlar, 1))
    return [a for a in adaylar if a]


KONU_SORGU = (  # komşu konu: konular sütununda öbek, yıldıza göre; tam konu adı Python'da süzülür
    f"SELECT {SUTUNLAR}, r.arsivli FROM ara JOIN repo r ON r.id = ara.rowid "  # noqa: S608  # sabit
    "WHERE ara MATCH ? AND (? IS NULL OR lower(r.dil) = ?) ORDER BY r.yildiz DESC LIMIT ?"
)


def konu_ara(konu: str, dil: str | None, yol: pathlib.Path | None = None) -> list:
    """Komşu konu araması (I-397) GitHub kotası yerine katalogda: konusu tam `konu` olan depolar,
    yıldıza göre ilk `KATALOG_AZAMI` (konu tırnaklı FTS5 öbeği). Dosya yoksa `Uygulanamaz`."""
    ifade = 'konular : "{}"'.format(" ".join(konu.replace('"', " ").replace("-", " ").split()))
    satirlar = _oku(yol, KONU_SORGU, (ifade, dil, dil, 5 * KATALOG_AZAMI))
    tam = [s for s in satirlar if konu in (s[2] or "").split()][:KATALOG_AZAMI]
    adaylar = (katalog_adayi(s, n) for n, s in enumerate(tam, 1))
    return [a for a in adaylar if a]


def konu_tara(sorgu: str, konu: str) -> list:
    """Komşu konu: önce katalogda (kotasız); katalog bu makinede yoksa GitHub aramasıyla."""
    try:
        return konu_ara(konu, kesif_sira.terimler(sorgu, kk.sozluk())[1])
    except Uygulanamaz:
        return kk.komsu_ara(sorgu, konu)


def katalog_tara(sorgu: str) -> list:
    """Sorgunun terim kümeleri ve dil süzgeciyle katalog araması (`once_var_mi` kaynağı)."""
    sozluk = kk.sozluk()
    return katalog_ara(kesif_sira.kumeler(sorgu, sozluk), kesif_sira.terimler(sorgu, sozluk)[1])


def katalogdan_doldur(adaylar: dict[str, dict], taranamadi: dict[str, str]) -> None:
    """Canlı verisi gelmeyen katalog adayının boş ("?") yıldız, itme ve lisans hücresini katalogdaki
    bayat değerle doldurur (not: `katalog_notu`); canlı değer hep önce gelir. Canlı okuma depoyu
    bulamadıysa (404: silinmiş ya da adı başkasına geçmiş) aday düşer."""
    for anahtar, a in list(adaylar.items()):
        bayat = a.pop("katalog", None)
        if not bayat or a["yildiz"] != "?":
            continue
        if "404" in taranamadi.get(f"repos/{a['ad']}", ""):
            del adaylar[anahtar]
            continue
        for alan in ("yildiz", "son_itme", "lisans"):
            if a.get(alan, "?") == "?":
                a[alan] = bayat[alan]
        a["arsiv"] = a.get("arsiv") or bayat["arsiv"]
        a["katalog_bayat"] = True


def katalog_notu(aday: dict) -> list[str]:
    """Kalite notu: ölçüler canlı değil, katalogdan (bayat) geldiyse söyler."""
    return ["ölçüler katalogdan (bayat)"] if aday.pop("katalog_bayat", False) else []
