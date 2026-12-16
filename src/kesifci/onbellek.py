"""Keşifçi'nin disk önbelleği (tek yer: `oku`, `yaz`; Homebrew dizini, model önerisi ve GitHub
cevapları kullanır): yazma atomik (aynı dizinde `mkstemp`, sonra `replace`; dizin 0700), okuma bağ
izlemez (`O_NOFOLLOW`); okunamayan ya da doğrulanamayan kayıt silinir ve ıska sayılır, gelecekteki
tarihli kayıt bayattır; disk hatası koşuyu düşürmez, not olur. GitHub cevaplarının isteğe bağlı
disk önbelleği (`once-var-mi --sinav … --onbellek`): aynı sınavı kotayı yakmadan yeniden koşmak
için. Açıkken aynı (yol, parametre, ham) çağrısının cevabı `TAZELIK` içinde diskten gelir; hata,
JSON olmayan (ham dışı) ve eksik bildirilen arama cevabı önbelleğe girmez (`saklanir`); açılışta
süresi dolan ve yarım kalan kayıtlar silinir, toplam `DISK_AZAMI`'yı aşarsa en eskiden silinir;
yazarken de bütçe tutulur (`BUTCE`: açılışta sayılır, her yazma ekler; aşılınca dizin bir kez
taranıp `DUSUK` oranına budanır). Her önbellek dizininde (GitHub, model, Homebrew) yarım kalmış
yazma süreçte bir kez silinir.
Kapalıyken (varsayılan) doğrudan `kesifci.dis.ag.github`; davranış aynıdır. Gövde ayrıştırılmış
nesne değil metin olarak saklanır (güvenilmeyen veri olarak kalır, ayrıştırma yine çağıranda).
Ayrıca koşu içi bellek (`kosu`, `bir_kez`): bir tarama boyunca aynı istek (alt sorgular aynı depoyu
zenginleştirir) bir kez gider; eşzamanlı aynı istek ilkini bekler, hata belleğe girmez."""

import contextlib
import dataclasses
import hashlib
import json
import os
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path

from kesifci import _dis

TAZELIK = 7 * 24 * 3600  # saniye: daha eski kayıt yok sayılır, ağdan tazelenir
DISK_AZAMI = 50 * 1024 * 1024  # bayt: GitHub disk önbelleğinin tavanı (aşınca en eskiden silinir)
YARIM_YAS = 60  # saniye: bundan eski `.yaz-*.tmp` yarım kalmış yazmadır (açılışta silinir)
DUSUK = 0.8  # tavan yazarken aşılınca bu orana dek budanır (her yazmada tarama olmasın)
DURUM: dict[str, Path | None] = {"dizin": None}
SAYAC = {"disk": 0, "ag": 0, "yazilamadi": 0}
KILIT = threading.Lock()  # sayaç ve koşu belleği eşzamanlı iş parçacıklarından yazılır


@dataclasses.dataclass
class Kosu:
    """Koşu içi bellek ve onu açık tutan blok sayısı (`kosu`)."""

    bellek: dict[str, Future[str]] | None = None
    acik: int = 0


KOSU = Kosu()
BUTCE = {"toplam": 0}  # açık GitHub önbelleğinin bu süreçteki boyut tahmini (bayt)
# bütçe, budama ve GitHub yazması tek kilitte (ayırma ile yazma arasında budama olmasın);
# yeniden girer: `yaz` içindeki `yarimlari_sil` de aynı kilidi alır
BUTCE_KILIDI = threading.RLock()
YARIMI_SILINEN: set[Path] = set()  # yarım yazması bu süreçte silinmiş dizinler


@contextlib.contextmanager
def kosu() -> Iterator[None]:
    """Blok boyunca koşu içi bellek açık. İç içe ya da eşzamanlı bloklar aynı belleği paylaşır;
    sayaçlıdır: açık son blok çıkınca bellek kapanır (çıkış sırası ne olursa olsun)."""
    with KILIT:
        KOSU.acik += 1
        if KOSU.acik == 1:
            KOSU.bellek = {}
    try:
        yield
    finally:
        with KILIT:
            KOSU.acik -= 1
            if not KOSU.acik:
                KOSU.bellek = None


def bir_kez(anahtar: str, getir: Callable[[], str]) -> str:
    """Koşu belleği açıksa aynı `anahtar` için `getir` bir kez çağrılır; eşzamanlı ikinci çağrı
    ilkinin sonucunu bekler. Hata belleğe girmez (sonraki çağrı yeniden dener)."""
    bellek = KOSU.bellek
    if bellek is None:
        return getir()
    with KILIT:
        gelecek, sahip = bellek.get(anahtar), False
        if gelecek is None:
            gelecek, sahip = bellek.setdefault(anahtar, Future()), True
    if not sahip:
        return gelecek.result()
    try:
        sonuc = getir()
    except BaseException as hata:
        with KILIT:
            bellek.pop(anahtar, None)
        gelecek.set_exception(hata)
        raise
    gelecek.set_result(sonuc)
    return sonuc


def koy(anahtar: str, metin: str) -> None:
    """Koşu belleği açıksa `anahtar`ın cevabı önceden konur (toplu okuma); varsa dokunulmaz."""
    if (bellek := KOSU.bellek) is None:
        return
    with KILIT:
        if anahtar not in bellek:
            bellek[anahtar] = gelecek = Future()
            gelecek.set_result(metin)


def bak(anahtar: str) -> str | None:
    """Koşu belleğinde bitmiş cevap; yoksa, sürüyorsa ya da hatalıysa None (ağa çıkmaz)."""
    gelecek = (KOSU.bellek or {}).get(anahtar)
    if gelecek is None or not gelecek.done() or gelecek.exception():
        return None
    return gelecek.result()


def _say(ad: str) -> None:
    with KILIT:
        SAYAC[ad] += 1


def dizin_kur(dizin: Path) -> None:
    """Önbellek dizini ve eksik üstleri 0700 kurulur (var olan dizine dokunulmaz)."""
    for d in reversed([d for d in (dizin, *dizin.parents) if not d.exists()]):
        d.mkdir(mode=0o700, exist_ok=True)


def _sil(yol: Path) -> None:
    with contextlib.suppress(OSError):
        yol.unlink()


def oku(
    yol: Path, tazelik: float | None, gecerli: Callable[[str], bool] | None = None
) -> tuple[str, float] | None:
    """Kayıt metni ve yaşı (sn) ya da ıska (None). Sembolik bağ, olağan olmayan dosya, gelecekteki
    tarihli ya da `tazelik`ten eski kayıt ıskadır; okunamayan, UTF-8 olmayan ya da `gecerli`den
    geçmeyen kayıt silinir (sonraki okuma yeniden indirir)."""
    yarimlari_sil(yol.parent)
    try:
        bilgi = yol.lstat()
    except OSError:
        return None
    yas = time.time() - bilgi.st_mtime
    if not stat.S_ISREG(bilgi.st_mode) or yas < 0 or (tazelik is not None and yas >= tazelik):
        return None
    try:
        with os.fdopen(os.open(yol, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8") as f:
            metin = f.read()
    except FileNotFoundError:  # okunurken silindi (budama, başka koşu): ıska; yerine geleni silme
        return None
    except (OSError, ValueError):  # UnicodeDecodeError dahil
        metin = None
    if metin is None or (gecerli is not None and not gecerli(metin)):
        _sil(yol)
        return None
    return metin, yas


def yaz(yol: Path, metin: str) -> str:
    """Atomik yazma: dizin 0700, aynı dizinde dışlayıcı geçici dosya, sonra `replace` (hedefteki
    bağ izlenmez, yerine dosya konur). Hata ölümcül değil: not döner (başarıda boş)."""
    gecici = None
    try:
        dizin_kur(yol.parent)
        yarimlari_sil(yol.parent)
        tanitici, ad = tempfile.mkstemp(dir=yol.parent, prefix=".yaz-", suffix=".tmp")
        gecici = Path(ad)
        with os.fdopen(tanitici, "w", encoding="utf-8") as f:
            f.write(metin)
        gecici.replace(yol)
    except OSError as hata:
        if gecici is not None:
            _sil(gecici)
        return f"önbellek yazılamadı ({type(hata).__name__})"
    return ""


def saklanir(metin: str) -> bool:
    """Cevap önbelleğe girer mi: ayrıştırılabilir JSON (bozuk ya da kesik değil) ve GitHub'ın eksik
    bildirdiği arama değil (`incomplete_results: true`; diskteki böyle kayıt da ıska, silinir)."""
    try:
        veri = _dis.json_oku(metin, tur=object)
    except _dis.Taranamadi:
        return False
    return not (isinstance(veri, dict) and veri.get("incomplete_results") is True)


def _eski_yarim(g: os.DirEntry[str]) -> bool:
    try:
        yas = time.time() - g.stat(follow_symlinks=False).st_mtime
    except OSError:
        return False
    return g.name.startswith(".yaz-") and g.name.endswith(".tmp") and yas > YARIM_YAS


def yarimlari_sil(dizin: Path) -> None:
    """Dizinde `YARIM_YAS`'tan eski yarım yazmalar (`.yaz-*.tmp`) silinir; süreçte dizin başına
    bir kez (okuma ve yazma çağırır)."""
    with BUTCE_KILIDI:
        if dizin in YARIMI_SILINEN:
            return
        YARIMI_SILINEN.add(dizin)
    with contextlib.suppress(OSError):
        for g in [g for g in os.scandir(dizin) if _eski_yarim(g)]:
            _sil(Path(g.path))


def bakim(dizin: Path, tazelik: float, azami: int) -> int:
    """Süresi dolmuş ya da gelecekteki tarihli kayıt ve yarım kalmış geçici dosya silinir;
    kalanların toplamı `azami` baytı aşarsa en eskiden silinir. Kalan toplamı döner (taranamazsa
    0). Hata ölümcül değil."""
    try:
        girdiler = list(os.scandir(dizin))
    except OSError:
        return 0
    simdi, kalan = time.time(), []
    for g in girdiler:
        with contextlib.suppress(OSError):
            bilgi = g.stat(follow_symlinks=False)
            yas, yarim = simdi - bilgi.st_mtime, g.name.startswith(".yaz-")
            if not stat.S_ISREG(bilgi.st_mode):
                continue
            if (yas > YARIM_YAS) if yarim else (yas < 0 or yas >= tazelik):
                _sil(Path(g.path))
            elif not yarim:
                kalan.append((bilgi.st_mtime, bilgi.st_size, Path(g.path)))
    toplam = sum(boyut for _, boyut, _ in kalan)
    for _, boyut, yol in sorted(kalan):
        if toplam <= azami:
            break
        _sil(yol)
        toplam -= boyut
    return toplam


def _butceli_yaz(dizin: Path, dosya: Path, metin: str) -> str:
    """Bütçeden yer ayırır, tavan aşılacaksa dizini bir kez tarayıp en eskiden `DUSUK` oranına
    dek budar ve yazar; üçü tek kilitte (başka yazarın ayırdığı ama yazmadığı yer budamada
    kaybolmaz; tarama yalnız aşımda). Dönüş `yaz`ınki."""
    boyut = len(metin.encode())
    with BUTCE_KILIDI:
        BUTCE["toplam"] += boyut
        if BUTCE["toplam"] > DISK_AZAMI:
            hedef = max(0, int(DISK_AZAMI * DUSUK) - boyut)
            BUTCE["toplam"] = bakim(dizin, TAZELIK, hedef) + boyut
        return yaz(dosya, metin)


@contextlib.contextmanager
def acik(dizin: Path | None) -> Iterator[dict[str, int]]:
    """`dizin` verilirse blok boyunca önbellek açık; diskten, ağdan gelen ve diske yazılamayan
    çağrı sayısını verir."""
    if dizin is not None:
        BUTCE["toplam"] = bakim(dizin, TAZELIK, DISK_AZAMI)
    DURUM["dizin"] = dizin
    SAYAC.update(disk=0, ag=0, yazilamadi=0)
    try:
        yield SAYAC
    finally:
        DURUM["dizin"] = None


def github(yol: str, parametre: dict[str, str | int] | None = None, ham: bool = False) -> str:
    """`kesifci.dis.ag.github` ile aynı imza; önbellek açıksa önce diske bakar."""
    dizin = DURUM["dizin"]
    if dizin is None:
        return _dis.github(yol, parametre, ham)
    anahtar = json.dumps([yol, parametre or {}, ham], sort_keys=True, ensure_ascii=False)
    dosya = dizin / f"{hashlib.sha256(anahtar.encode()).hexdigest()}.txt"
    if (kayit := oku(dosya, TAZELIK, None if ham else saklanir)) is not None:
        _say("disk")
        return kayit[0]
    metin = _dis.github(yol, parametre, ham)
    _say("ag")
    if (ham or saklanir(metin)) and _butceli_yaz(dizin, dosya, metin):
        _say("yazilamadi")
    return metin
