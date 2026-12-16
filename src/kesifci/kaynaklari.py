"""once-var-mi'nin dış kaynak okumaları (ağ; `omurga/kesif/once_var_mi.py` çağırır): GitHub
araması (sorgu varyantlarıyla), Hacker News, npm, crates.io, isteğe bağlı sahibin yıldızları; aday
zenginleştirmesi `zengin.py`'de, aynı tekil okumalarla (`gh_oku`, `https_oku`). Her çağrı
`omurga.ag` üzerinden (paketin dış kapısı `_dis`; yalnız https, anahtarsız, `gh` liste
argümanıyla); hata `Taranamadi`, değer uydurulmaz. Bağımsız istekler eşzamanlı koşar
(`eszamanli`; aynı anda kaç istek ve arama kotası `omurga.ag`'de), sonuçlar sırayla işlenir:
çıktı sıralı koşuyla aynıdır. Koşu içi aynı istek bir kez gider (`onbellek.bir_kez`). Saf eşleme
`omurga/kesif/kurallar/`."""

import contextlib
import functools
import sqlite3
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait

from omurga.kesif import butce, onbellek, toplu
from omurga.kesif._dis import (
    BICIM_HATASI,
    Taranamadi,
    Uygulanamaz,
    getir,
    json_oku,
    kaynaklar,
    sema,
    toml_oku,
)
from omurga.kesif.kurallar import siralama, temel
from omurga.kesif.onbellek import github

SOZLUK = "omurga/kesif/sozluk.toml"
GITHUB_AZAMI, HN_AZAMI, PAKET_AZAMI = 10, 10, 10
PAKET_METNI = 64  # npm arama metni en çok 64 karakter (400 ERR_TEXT_LENGTH)
YILDIZ_SAYFA, YILDIZ_AZAMI = 30, 5
# beklenmeyen (iç) hata: tek kaynağı ya da adayı düşürür, koşuyu değil ("iç hata: Sınıf")
IC_HATA = (ArithmeticError, LookupError, RuntimeError, OSError, AssertionError, sqlite3.Error)
HATA = (Taranamadi, *BICIM_HATASI, *IC_HATA)
KILIT = threading.Lock()  # ilerleme satırı eşzamanlı taramalardan


def neden(hata: BaseException) -> str:
    """Hata notu: ağ ya da biçim hatası kendi iletisiyle, beklenmeyen hata "iç hata: Sınıf"."""
    return (
        str(hata)
        if isinstance(hata, (Taranamadi, *BICIM_HATASI))
        else f"iç hata: {type(hata).__name__}"
    )


ILERLEME: dict[str, float | str | None] = {"bas": None, "son": None}  # komut açar (stderr)


def ilerle(asama: str, tekrar: bool = False) -> None:
    """Uzun koşuda stderr'e kısa aşama satırı (yalnız komut açtıysa; stdout ve JSON temiz kalır):
    aşama (":"den önceki sözcük: arıyor, zenginleştiriyor, model, bekliyor) değiştikçe tek satır;
    `tekrar` (bekleme nabzı) her seferinde."""
    if not isinstance(bas := ILERLEME["bas"], float):
        return
    ad = asama.split(":", maxsplit=1)[0]
    with KILIT:
        if not tekrar and ILERLEME["son"] == ad:
            return
        ILERLEME["son"] = None if tekrar else ad
        satir = f"once-var-mi: [{time.monotonic() - bas:3.0f} sn] {temel.temizle(asama)}"
        print(satir, file=sys.stderr, flush=True)


@contextlib.contextmanager
def havuz(isci: int) -> Iterator[ThreadPoolExecutor]:
    """İş parçacığı havuzu; çıkışta beklemez, bekleyen işleri iptal eder (Ctrl-C ikinci kez
    gerekmesin, koşan iş kendi zaman aşımıyla biter)."""
    h = ThreadPoolExecutor(max_workers=max(1, isci))
    try:
        yield h
    finally:
        h.shutdown(wait=False, cancel_futures=True)


def eszamanli[T](isler: Sequence[Callable[[], T]]) -> list[Future[T]]:
    """Bağımsız işleri eşzamanlı koşar, hepsini bekler; sırası korunmuş, bitmiş `Future`'lar
    (hata `result()`'ta yeniden çıkar: çağıran sıralı koşudaki gibi yakalar)."""
    with havuz(len(isler)) as h:
        gelecekler = [h.submit(i) for i in isler]
        wait(gelecekler)
    return gelecekler


def gh_oku(yol: str, parametre: dict[str, str | int] | None = None, ham: bool = False) -> str:
    """GitHub okuması, koşu içinde aynı istek bir kez (`onbellek.bir_kez`); depo ölçüsü ve README
    açıksa kalıcı önbellekten (`toplu.kalici`)."""
    anahtar = toplu.anahtar(yol, parametre, ham)
    if ham:  # çağrı biçimi eskisiyle aynı (sahte ağ ve önbellek anahtarı aynı imzayı görür)
        oku = functools.partial(github, yol, parametre, ham=True)
        return onbellek.bir_kez(anahtar, lambda: toplu.kalici(yol, True, oku))
    if parametre is None:
        return onbellek.bir_kez(anahtar, lambda: toplu.kalici(yol, False, lambda: github(yol)))
    return onbellek.bir_kez(anahtar, lambda: github(yol, parametre))


def https_oku(adres: str) -> str:
    """HTTPS okuması, koşu içinde aynı adres bir kez."""
    return onbellek.bir_kez(repr(("https", adres)), lambda: getir(adres))


@functools.cache
def sozluk() -> siralama.Sozluk:
    """Sorgu genişletme sözlüğü (`SOZLUK`; repo içi, şemalı)."""
    veri = toml_oku(SOZLUK)
    if sorunlar := sema.denetleyici("kesif_sozluk")(veri):
        raise SystemExit(f"once-var-mi: {SOZLUK} şemaya uymuyor: {sorunlar}")
    return veri


def github_ara(
    sorgu: str, guclu: Sequence[tuple[str, str]] = ()
) -> tuple[list[temel.Aday], list[str]]:
    """GitHub repo araması varyantlarla (`siralama.varyantlar`); her varyanttaki sırası adayın
    `rrf`'sine eklenir (`siralama.rrf`). (adaylar, taranamayan ya da eksik varyantlar: biçim dışı
    öğe, `incomplete_results`; adaylar korunur); hiçbiri taranamazsa `Taranamadi`. Arama hakkı
    (30/dk, paralel koşularla paylaşılır) dolduğu için düşen varyant hak beklenerek bir tur daha
    sırayla denenir (`_hakla_yeniden`): bekleyip tamamlanan eksik sayılmaz; yine düşen atlanmıştır
    (kayıtta "· hak") ve eksik sayılır."""
    adaylar, hatalar = {}, []
    varyant = butce.planla(sorgu, sozluk(), siralama.varyantlar(sorgu, sozluk(), guclu=guclu))
    ara = [
        functools.partial(gh_oku, "search/repositories", {"q": q, "per_page": GITHUB_AZAMI} | sira)
        for q, sira in ((q, {"sort": s} if s else {}) for q, s in varyant)
    ]
    cevaplar = _hakla_yeniden(ara, eszamanli(ara))
    for (q, _), cevap in zip(varyant, cevaplar, strict=True):
        try:
            if hak_doldu(cevap.exception()):
                butce.yaz("atlanan", f"{q} · hak")
            sayfa = json_oku(cevap.result())
            butce.yaz("kullanilan", q)
            iyi, bozuk = temel.repo_listesi(sayfa.get("items", []))
            if bozuk:  # iyi öğeler kalır; sayfa eksik
                hatalar.append(f"{q}: {bozuk} öğe biçim dışı")
            if sayfa.get("incomplete_results") is True:  # GitHub aramayı bitiremedi
                hatalar.append(f"{q}: GitHub sonucu eksik bildirdi (incomplete_results)")
            for sira_no, r in iyi:
                a = adaylar.setdefault(r["ad"].lower(), r | {"rrf": 0.0})
                a["rrf"] += siralama.rrf(sira_no)
                a["readme"] = a.get("readme") or siralama.README in q
        except Uygulanamaz:
            continue  # GitHub bu varyantı kabul etmedi (422): varyant uygulanamaz, eksik değil
        except HATA as hata:
            hatalar.append(f"{q}: {neden(hata)}")
    if hatalar and not adaylar:
        raise Taranamadi("; ".join(hatalar)[:300])
    return list(adaylar.values()), hatalar


def hak_doldu(hata: BaseException | None) -> bool:
    """GitHub arama hakkı doldu mu (403 ya da 429, iletide "rate limit"; ikincil sınır da)."""
    if not isinstance(hata, Taranamadi) or hata.http.durum not in (403, 429):
        return False
    return "rate limit" in f"{hata} {hata.http.ileti}".lower()


def _hakla_yeniden[T](isler: Sequence[Callable[[], T]], ilk: list[Future[T]]) -> list[Future[T]]:
    """Hakkı dolduğu için düşen işler sırayla bir kez daha (`omurga.ag` hakkın açılmasını en çok
    `KOTA_TAVANI` bekler); öteki sonuçlar olduğu gibi."""
    sonuc = list(ilk)
    for i, gelecek in enumerate(ilk):
        if hak_doldu(gelecek.exception()):
            sonuc[i] = eszamanli([isler[i]])[0]
    return sonuc


def komsu_ara(sorgu: str, konu: str) -> list[temel.Aday]:
    """Komşu konuyla ikinci tur (`topic:<konu>`, yıldıza göre, sorgunun dil süzgeciyle; I-397)."""
    _, dil = siralama.terimler(sorgu, sozluk())
    q = f"topic:{konu}" + (f" language:{dil}" if dil else "")
    bulunan = json_oku(
        gh_oku("search/repositories", {"q": q, "per_page": GITHUB_AZAMI, "sort": "stars"})
    )
    iyi, _ = temel.repo_listesi(bulunan.get("items", []))
    return [a | {"rrf": siralama.rrf(n)} for n, a in iyi]


def hn_ara(sorgu: str) -> list[temel.Aday]:
    """Hacker News (Algolia): yalnız GitHub deposuna bağlanan, başlığında sorgu terimi geçenler."""
    terimler, _ = siralama.terimler(sorgu, sozluk())
    adres = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
        {"query": " ".join(terimler) or sorgu, "tags": "story", "hitsPerPage": HN_AZAMI}
    )
    kumeler, adaylar = siralama.kumeler(sorgu, sozluk()), []
    for h in json_oku(https_oku(adres)).get("hits", []):
        if siralama.hn_uygun(h.get("title") or "", h.get("url"), kumeler):
            aday = temel.aday_linkten(h["title"], h["url"])
            aday["hn"] = f"{h.get('points', '?')} puan"
            adaylar.append(aday)
    return adaylar


def paket_ara(sorgu: str, kayit: str) -> list[temel.Aday]:
    """npm ya da crates.io araması (dil süzgeci başka dilse bakılmaz: boş)."""
    terimler, dil = siralama.terimler(sorgu, sozluk())
    metin = urllib.parse.quote(siralama.sigdir(terimler or [sorgu], PAKET_METNI))
    if kayit == "npm":
        if dil not in (None, "javascript", "typescript"):
            return []
        adres = f"https://registry.npmjs.org/-/v1/search?text={metin}&size={PAKET_AZAMI}"
        bulunan = json_oku(https_oku(adres)).get("objects", [])
        adaylar = [temel.npm_adayi(o, kaynaklar.github_deposu) for o in bulunan]
    elif dil not in (None, "rust"):
        return []
    else:
        adres = f"https://crates.io/api/v1/crates?q={metin}&per_page={PAKET_AZAMI}"
        bulunan = json_oku(https_oku(adres)).get("crates", [])
        adaylar = [temel.crate_adayi(c, kaynaklar.github_deposu) for c in bulunan]
    return [a | {"rrf": siralama.rrf(n)} for n, a in enumerate(adaylar, 1)]


@functools.cache
def yildizlar() -> tuple[temel.Aday, ...]:
    """Sahibin GitHub yıldızları (`gh` kimliğiyle; sayfalı, en çok `YILDIZ_SAYFA` × 100)."""
    hepsi = []
    for sayfa in range(1, YILDIZ_SAYFA + 1):
        parca = json_oku(github("user/starred", {"per_page": 100, "page": sayfa}), tur=list)
        hepsi += [a for _, a in temel.repo_listesi(parca)[0]]
        if len(parca) < 100:
            break
    return tuple(hepsi)


def yildizli_ara(sorgu: str) -> list[temel.Aday]:
    """Yıldızlı depolardan terimlerin en az üçte ikisi adında/açıklamasında/konusunda geçenler."""
    kumeler = siralama.kumeler(sorgu, sozluk())
    uyan = [a for a in yildizlar() if siralama.ilgi(a, kumeler) >= 2 / 3]
    uyan.sort(key=lambda a: -siralama.ilgi(a, kumeler))
    return [dict(a, kaynak=[]) for a in uyan[:YILDIZ_AZAMI]]
