"""Yerel katalog kaynağı: OSSInsight (PingCAP) GitHub depo dökümünden (ODC-BY; 2026-10-22'de dondu)
süzülmüş SQLite FTS5 dosyası (yıldız ≥ 50, fork değil; ad, açıklama, konular, Homebrew anlatımı).
Ağsız ve kotasızdır; açıklaması zayıf yerleşik aracı konusu ya da Homebrew anlatımıyla bulur. Dosya
depoya girmez: yolu `LONCA_KATALOG` ya da `$XDG_CACHE_HOME`/`~/.cache` altında `lonca/katalog/
katalog.db`; üretimi `omurga/kesif/katalog_kur.py`. Dosya yoksa kaynak bu makinede uygulanamaz
(soru ölçülemez olmaz). Salt okur açılır; sorgu parametrelidir, terimler FTS5 dizgesi olarak
tırnaklanır. Yıldız ve itme tarihi bayattır: yalnız canlı verisi gelmeyen adayın boş hücresine."""

import contextlib
import itertools
import math
import os
import pathlib
import re
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Sequence
from datetime import UTC, datetime

from omurga.kesif import kaynaklari as kk
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar import siralama, temel

KOMSU_AZAMI = 3  # komşu konu araması en çok

KATALOG_AZAMI = 10
ATIF = "OSSInsight (PingCAP), ODC-BY"
TAZE_ATIF = (
    "ClickHouse play github_repos_history (GitHub üst verisi; lisans belirsiz, demo hizmeti)"
)
SUTUNLAR = "r.ad, r.aciklama, r.konular, r.brew, r.yildiz, r.lisans, r.dil, r.pushed_at"
SORGU = (  # bm25 × log yıldız: denemenin S2 sıralaması (alanlar eşit ağırlıkta)
    f"SELECT {SUTUNLAR}, r.arsivli FROM ara JOIN repo r ON r.id = ara.rowid "  # noqa: S608  # sabit
    "WHERE ara MATCH ? AND (? IS NULL OR lower(r.dil) = ?) "
    "ORDER BY bm25(ara) * log10(r.yildiz + 10) LIMIT ?"
)
YILDIZSIZ = (  # ek kanallar (`kucuk`): saf bm25, 5 × `KATALOG_AZAMI` (küçük araç puanına havuz)
    SORGU.replace(" * log10(r.yildiz + 10)", "").replace("LIMIT ?", "LIMIT 5 * ?")
)
DONMA = "2026-10-22"  # dökümün donduğu gün (güncellik buna göre; `kurallar.kucuk_puan`)


def katalog_yolu() -> pathlib.Path:
    """Katalog dosyası: `LONCA_KATALOG` ya da kullanıcı önbelleğinde `lonca/katalog/katalog.db`."""
    if yol := os.environ.get("LONCA_KATALOG"):
        return pathlib.Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(kok) / "lonca" / "katalog" / "katalog.db"


def taze_yolu() -> pathlib.Path:
    """Taze katalog (`katalog_kur.taze`, aynı şema): `LONCA_TAZE` ya da katalog yanında taze.db."""
    if yol := os.environ.get("LONCA_TAZE"):
        return pathlib.Path(yol)
    return katalog_yolu().with_name("taze.db")


def adlar(yol: pathlib.Path | None = None) -> set[str]:
    """Katalogdaki depo adları (küçük harf; taze katalog bunları atlar). Dosya yoksa boş."""
    try:
        return {ad.lower() for (ad,) in _oku(yol, "SELECT ad FROM repo", ())}
    except Uygulanamaz:
        return set()


def meta(yol: pathlib.Path | None = None) -> dict[str, str]:
    """Dosyanın `meta` tablosu (üretim tarihi, kaynak); dosya yoksa ya da bozuksa boş."""
    try:
        return {str(a): str(d) for a, d in _oku(yol, "SELECT anahtar, deger FROM meta", ())}
    except Uygulanamaz:
        return {}


def fts_ifadesi(kumeler: Iterable[set[str]]) -> str:
    """Terim kümelerinden FTS5 sorgusu: küme içi ve kümeler arası VEYA; her terim çift tırnaklı
    dizge (içindeki tırnak ikilenir), böylece kullanıcı terimi FTS5 işleci olamaz."""
    terimler = sorted({t for k in kumeler for t in k if t.strip()})
    return " OR ".join(_tirnak(t) for t in terimler)


def _lisans(anahtar: str | None) -> str:
    """GitHub lisans anahtarı (mit, other) tablo biçimine (MIT, NOASSERTION); boşsa "yok"."""
    if not anahtar:
        return "yok"
    return "NOASSERTION" if anahtar == "other" else anahtar.upper()


def katalog_adayi(satir: tuple, sira: int) -> dict | None:
    """Katalog satırından aday. Canlı ölçüler "?" kalır (GitHub ya da zenginleştirme doldurur);
    katalogdaki bayat değerler `katalog` alanında bekler (`katalogdan_doldur`)."""
    ad, aciklama, konular, brew, yildiz, lisans, dil, itme, arsiv = satir
    if not isinstance(ad, str) or not temel.REPO_ADI.fullmatch(ad):
        return None  # güvenilmeyen döküm satırı: depo adı değilse aday olmaz
    bayat = {"yildiz": yildiz, "son_itme": (itme or "?")[:10], "lisans": _lisans(lisans)}
    return temel.bos_aday(ad, f"https://github.com/{ad}") | {
        "metin": " ".join(m[: temel.ACIKLAMA_AZAMI] for m in (ad, aciklama, konular, brew) if m),
        "konular": (konular or "").split(),
        "dil": dil or "",
        "aciklama": aciklama or "?",
        "rrf": siralama.rrf(sira),
        "katalog": bayat | {"arsiv": bool(arsiv)},
    }


@contextlib.contextmanager
def _baglan(yol: pathlib.Path | None) -> Iterator[sqlite3.Connection]:
    """Kataloğu salt okur açar. Dosya yoksa ya da bozuk/eski şemalıysa `Uygulanamaz` (tabloda
    neden ve "yeniden üret"; soru ölçülemez olmaz)."""
    yol = yol or katalog_yolu()
    if not yol.is_file():
        raise Uygulanamaz(
            f"katalog dosyası bu makinede yok ({yol}; kur: python -m omurga katalog-kur)"
        )
    try:
        adres = f"{yol.resolve().as_uri()}?mode=ro"
        with contextlib.closing(sqlite3.connect(adres, uri=True)) as baglanti:
            yield baglanti
    except sqlite3.Error as hata:
        raise Uygulanamaz(
            f"katalog bozuk: yeniden üret (python -m omurga katalog-kur; {hata})"[:160]
        ) from hata


def _oku(yol: pathlib.Path | None, sorgu: str, parametre: tuple) -> list:
    """Parametreli sorguyu salt okur katalogda koşar (`_baglan`)."""
    with _baglan(yol) as baglanti:
        return baglanti.execute(sorgu, parametre).fetchall()


def _tirnak(terim: str) -> str:
    """Terimi FTS5 dizgesi yapar (içindeki tırnak ikilenir): kullanıcı terimi işleç olamaz."""
    return '"{}"'.format(terim.replace('"', '""'))


IKILI_EN_AZ = 10  # katalogda birlikte en az bu kadar depoda geçen terim çifti (seyrek çift gürültü)


def cumle_ikilileri(terimler: list[str], yol: pathlib.Path | None = None) -> list[tuple[str, str]]:
    """Uzun cümlenin terim çiftleri, katalogda birlikte geçme gücüne (PMI: çiftin belge sayısı ×
    N / iki terimin belge sayıları çarpımı) göre: "tls certificates", "amazon s3", "disk space"
    gibi kavram öbekleri "sits front" gibi komşu dolgu çiftlerinden önce. Model yok; katalog
    yoksa ya da çift yoksa boş (çağıran cümle sırasına döner)."""
    try:
        with _baglan(yol) as b:
            say = b.execute("SELECT count(*) FROM ara").fetchone()[0]
            df = {t: _sayi(b, t) for t in terimler}
            ciftler = [(x, y, _sayi(b, x, y)) for x, y in itertools.combinations(terimler, 2)]
    except Uygulanamaz:
        return []
    guc = [(math.log(n * say / (df[x] * df[y])), x, y) for x, y, n in ciftler if n >= IKILI_EN_AZ]
    return [(x, y) for _, x, y in sorted(guc, key=lambda g: -g[0])]


def _sayi(baglanti: sqlite3.Connection, *terimler: str) -> int:
    ifade = " AND ".join(_tirnak(t) for t in terimler)
    return baglanti.execute("SELECT count(*) FROM ara WHERE ara MATCH ?", (ifade,)).fetchone()[0]


def katalog_ara(
    kumeler: list[set[str]], dil: str | None, yol: pathlib.Path | None = None, sorgu: str = SORGU
) -> list:
    """Katalogda bm25 × log yıldız sırasıyla (`sorgu`: `YILDIZSIZ` saf bm25) ilk `KATALOG_AZAMI`
    aday (dil süzgeciyle). Dosya yoksa ya da bozuksa `Uygulanamaz` (`_oku`)."""
    ifade = fts_ifadesi(kumeler)
    satirlar = _oku(yol, sorgu, (ifade or '""', dil, dil, KATALOG_AZAMI))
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
        return konu_ara(konu, siralama.terimler(sorgu, kk.sozluk())[1])
    except Uygulanamaz:
        return kk.komsu_ara(sorgu, konu)


def guclu_ikililer(sorgu: str) -> list[tuple[str, str]]:
    """Uzun cümlede (`siralama.UZUN`'dan çok terim) GitHub varyantlarına güçlü çiftler."""
    terimler, _ = siralama.terimler(sorgu, kk.sozluk())
    return cumle_ikilileri(terimler) if len(terimler) > siralama.UZUN else []


def katalog_tara(sorgu: str) -> list:
    """Sorgunun terim kümeleri ve dil süzgeciyle katalog araması (`once_var_mi` kaynağı)."""
    sozluk = kk.sozluk()
    return katalog_ara(siralama.kumeler(sorgu, sozluk), siralama.terimler(sorgu, sozluk)[1])


AD_SORGU = (  # model ad tahmini: tam "sahip/ad" ya da yalnız depo adı (o adlı en yıldızlılar)
    "SELECT r.ad, r.aciklama, r.konular, r.brew, r.yildiz, r.lisans, r.dil, r.pushed_at, r.arsivli "
    "FROM repo r WHERE lower(r.ad) = ? OR (? AND lower(r.ad) LIKE ? ESCAPE '\\') "
    "ORDER BY r.yildiz DESC LIMIT 10"
)
AD = re.compile(r"[\w.-]+(?:/[\w.-]+)?")


def _ad_sec(satirlar: list, ad: str, kumeler: Sequence[set[str]]) -> list[tuple]:
    """Ad tahmininin depo satırı: "sahip/ad" tam eşleşmesi; yalnız ad verilmişse ve o adda tek depo
    varsa (ya da ihtiyaç terimi verilmediyse) en yıldızlısı; birden çoksa (ad çakışması: cog,
    fabric) ihtiyaçla açıklama örtüşmesi (`ilgi`) tek başına en yüksek olan; hiçbiri örtüşmüyor
    ya da en iyiler eşitse belirsiz: boş (aday yapılmaz; yıldız ad çakışmasını çözmez)."""
    if "/" in ad or len(satirlar) <= 1 or not kumeler:
        return satirlar[:1]
    ilgi = [siralama.ilgi({"ad": r[0], "metin": " ".join(filter(None, r[:4]))}, kumeler)
            for r in satirlar]  # fmt: skip
    en_iyi = max(ilgi)
    return [satirlar[ilgi.index(en_iyi)]] if en_iyi > 0 and ilgi.count(en_iyi) == 1 else []


def ad_coz(
    adlar: list[str], kumeler: Sequence[set[str]] = (), yol: pathlib.Path | None = None
) -> list:
    """Model ad tahminlerinden yalnız katalogda bulunan depolar (aday uydurulmaz): "sahip/ad" tam
    eşleşir; yalnız ad verilmişse o adlı depo, ad çakışmasında ihtiyacın terim kümeleriyle
    (`kumeler`) açıklaması örtüşenler (`_ad_sec`). Biçim dışı ad atlanır."""
    bulunan = []
    for ham in adlar:
        ad = "-".join(ham.strip().lower().split())
        if not AD.fullmatch(ad):
            continue
        desen = "%/" + re.sub(r"([\\%_])", r"\\\1", ad)
        for satir in _ad_sec(_oku(yol, AD_SORGU, (ad, "/" not in ad, desen)), ad, kumeler):
            aday = katalog_adayi(satir, len(bulunan) + 1)
            if aday and aday["ad"].lower() not in {b["ad"].lower() for b in bulunan}:
                bulunan.append(aday)
    return bulunan


def katalogdan_doldur(adaylar: dict[str, dict], yok: Collection[str]) -> None:
    """Canlı verisi gelmeyen katalog adayının boş ("?") yıldız, itme ve lisans hücresini katalogdaki
    bayat değerle doldurur (not: `katalog_notu`); canlı değer hep önce gelir. Canlı okuma depoyu
    bulamadıysa (`yok`: HTTP 404 ile doğrulanmış; silinmiş ya da adı başkasına geçmiş) aday
    düşer."""
    for anahtar, a in list(adaylar.items()):
        bayat = a.pop("katalog", None)
        if not bayat or a["yildiz"] != "?":
            continue
        if a["ad"].lower() in yok:
            del adaylar[anahtar]
            continue
        for alan in ("yildiz", "son_itme", "lisans"):
            if a.get(alan, "?") == "?":
                a[alan] = bayat[alan]
        a["arsiv"] = a.get("arsiv") or bayat["arsiv"]
        a["katalog_bayat"] = True


def katalog_notu(aday: dict) -> list[str]:
    """Kalite notu: ölçüler canlı değil, katalogdan (bayat) geldiyse söyler."""
    return ["ölçüler katalogdan (bayat)"] if aday.get("katalog_bayat") else []


def komsu_tara(
    sorgu: str,
    adaylar: dict[str, temel.Aday],
    terim: list[set[str]],
    durum: tuple[list[str], dict[str, str], list[str]],
) -> list[str]:
    """Etrafına da bak (I-397): ilk adayların sık konularıyla en çok `KOMSU_AZAMI` ek arama (önce
    yerel katalogda, yoksa GitHub'da: `konu_tara`);
    bulunan aday "komşu (topic:…)" işaretlenir. Aranan konuları döndürür."""
    bakilan, taranamadi, yok = durum
    ilk = siralama.sirala(adaylar.values(), terim, datetime.now(UTC).date())[:10]
    konular = siralama.komsu_konular(ilk, terim, set(kk.sozluk()["genel_konular"]), KOMSU_AZAMI)
    try:
        for konu in konular:
            temel.ekle(adaylar, konu_tara(sorgu, konu), f"komşu (topic:{konu})")
    except kk.HATA as hata:
        taranamadi["komşu"] = kk.neden(hata)[:200]
        return konular
    katalogdan_doldur(adaylar, yok)  # katalogdan gelen komşuların bayat ölçüleri
    if konular:
        bakilan.append("komşu")
    return konular
