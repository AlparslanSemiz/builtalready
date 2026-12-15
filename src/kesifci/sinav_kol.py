"""Kalıcı sınavın ölçüm kolları ve sayaçları (`once-var-mi --sinav`). Model açıkken cümle sorusu
iki tabanla da ölçülür, böylece model yolunun kazancı "modelin zaten bildiği"nden ayrılır:
`cumle-ad` (arama hattı yok: modelin ad tahminleri yerel katalogdan çözülmüş sırasıyla) ve
`cumle-sorgu` (ad tahmini kapalı: özgün liste ve model sorgularının listeleri RRF ile, ürünün
`model.genislet` kaynaşmasıyla aynı). Model önerisi soru başına bir kez alınır (`--taze-model`
önbelleği atlar); taze mi önbellekten mi sayılır. Ağ ve model çağrıları Python denetim kancasıyla
(`sys.addaudithook`: `urllib.Request`, Codex ve öteki süreçler: GitHub CLI) sayılır; araç
değişmez."""

import contextlib
import copy
import functools
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import PurePath
from typing import Any

from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.sinav import TABAN

Tara = Callable[[str, bool], dict[str, Any]]  # (sorgu, model açık mı) → `once_var_mi.tara` sonucu
KILIT = threading.Lock()
DURUM: dict[str, Any] = {"sayac": None, "kanca": False}  # açık sayaç; kanca bir kez kurulur


def _kanca(olay: str, arg: tuple[Any, ...]) -> None:
    """Denetim olayı: HTTPS isteği ya da süreç başlatma."""
    if (sayac := DURUM["sayac"]) is None or olay not in ("urllib.Request", "subprocess.Popen"):
        return
    tur_ = "https" if olay == "urllib.Request" else _surec_turu(arg[1])
    with KILIT:
        sayac[tur_] += 1


def _surec_turu(argv: object) -> str:
    """Codex (doğrudan ya da `ocak` sarmalayıcısı) "model"; öteki süreç (tarama yolunda yalnız
    GitHub CLI) "surec"."""
    komut = [str(a) for a in argv] if isinstance(argv, list | tuple) else [str(argv)]
    ad = PurePath(komut[0]).name if komut else ""
    return "model" if ad == "codex" or "mufettis-codex" in komut else "surec"


@contextlib.contextmanager
def cagri_sayaci() -> Iterator[dict[str, int]]:
    """Blok boyunca HTTPS isteği, Codex süreci ve öteki süreç (GitHub CLI) sayısı (eşzamanlı iş
    parçacıkları dahil)."""
    if not DURUM["kanca"]:
        sys.addaudithook(_kanca)  # kaldırılamaz: sayaç kapalıyken hiçbir şey yapmaz
        DURUM["kanca"] = True
    DURUM["sayac"] = sayac = {"https": 0, "surec": 0, "model": 0}
    try:
        yield sayac
    finally:
        DURUM["sayac"] = None


class Olcer:
    """Soru × kip sonucu; tarama sonucu ve model önerisi koşu içinde bir kez alınır (`unut`
    yeniden ölçüm için siler). Kısa sorgu model görmez: iki kipte bir kez taranır."""

    def __init__(self, tara: Tara, sayac: dict[str, int], taze: bool = False) -> None:
        self.tara, self.sayac, self.taze = tara, sayac, taze
        self.bellek: dict[tuple[str, bool], dict[str, Any]] = {}
        self.modelli: dict[str, dict[str, Any]] = {}  # cümlenin son model açık sonucu (unutulmaz)
        self.oneriler: dict[str, dict[str, Any] | str] = {}  # öneri ya da düşme nedeni
        self.model_cevabi = {"taze": 0, "onbellek": 0, "dustu": 0}

    def sonuc(self, kip: str, metin: str) -> dict[str, Any]:
        """Kipin sonucu (`once_var_mi.tara` biçimi); taban kolu yalnız model yolunun açıldığı
        cümlede ayrıdır (kısa metinde ürün de modele sormaz: model kapalı sonucu)."""
        cumle = km.cumle_mi(metin)
        if kip in TABAN and cumle:
            o = self._oneri(metin)
            if isinstance(o, str):
                return _bos({"model": o})
            return self._yalniz_ad(metin, o) if kip == "cumle-ad" else self._yalniz_sorgu(metin, o)
        return self._tara(metin, kip.endswith("-acik") and cumle)

    def model_sonuclari(self) -> list[dict[str, Any]]:
        """Model açık taranan cümlelerin son sonuçları (model yolu gerçekten kullanıldı mı)."""
        return list(self.modelli.values())

    def unut(self, metin: str) -> None:
        """Metnin tarama sonuçlarını, düşmüş önerisini ve öneri sorgularının sonuçlarını siler."""
        o = self.oneriler.get(metin)
        sorgular = o["queries"] if isinstance(o, dict) else []
        if isinstance(o, str):
            del self.oneriler[metin]
        for anahtar in [a for a in self.bellek if a[0] in (metin, *sorgular)]:
            del self.bellek[anahtar]

    def _tara(self, metin: str, acik: bool) -> dict[str, Any]:
        if (metin, acik) not in self.bellek:
            self.bellek[(metin, acik)] = self.tara(metin, acik)
            if acik:
                self.modelli[metin] = self.bellek[(metin, acik)]
        return self.bellek[(metin, acik)]

    def _oneri(self, metin: str) -> dict[str, Any] | str:
        if metin not in self.oneriler:
            once = self.sayac["model"]
            try:
                self.oneriler[metin] = km.oneri(metin, taze=self.taze)[0]
                self.model_cevabi["taze" if self.sayac["model"] > once else "onbellek"] += 1
            except km.ModelYok as yok:
                self.oneriler[metin] = f"model yolu kullanılamadı: {yok}"
                self.model_cevabi["dustu"] += 1
        return self.oneriler[metin]

    def _yalniz_ad(self, metin: str, o: dict[str, Any]) -> dict[str, Any]:
        """Arama hattı yok: ad tahminleri, katalogda çözülen sırayla (ürünle aynı çözüm)."""
        sozluk = kk.sozluk()
        kumeler = [k for q in (metin, *o["queries"]) for k in siralama.kumeler(q, sozluk)]
        try:
            adlar = kc.ad_coz(o["names"], kumeler)
        except Uygulanamaz as yok:  # katalog yok: taban ölçülemez
            return _bos({"katalog": str(yok)[:120]})
        return _bos({}) | {"adaylar": adlar, "bakilan_kaynaklar": ["model-ad"]}

    def _yalniz_sorgu(self, metin: str, o: dict[str, Any]) -> dict[str, Any]:
        """Ad tahmini kapalı: özgün liste (yarım oy) ve model sorgularının listeleri RRF ile."""
        isler = [functools.partial(self._tara, q, False) for q in o["queries"]]
        ekler = [copy.deepcopy(e.result()) for e in kk.eszamanli(isler)]
        sonuc = copy.deepcopy(self._tara(metin, False))
        for ek in ekler:
            for ad, neden in ek["taranamadi"].items():
                sonuc["taranamadi"].setdefault(ad, neden)
        sonuc["adaylar"] = siralama.kaynastir(sonuc["adaylar"], [e["adaylar"] for e in ekler], [])
        return sonuc


def _bos(taranamadi: dict[str, str]) -> dict[str, Any]:
    return {"adaylar": [], "taranamadi": taranamadi, "bakilan_kaynaklar": [], "uygulanamaz": {},
            "model": ""}  # fmt: skip
