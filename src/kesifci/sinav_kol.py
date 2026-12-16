"""Kalıcı sınavın ölçüm kolları ve sayaçları (`once-var-mi --sinav`). Model açıkken cümle sorusu
iki tabanla da ölçülür, böylece model yolunun kazancı "modelin zaten bildiği"nden ayrılır:
`cumle-ad` (arama hattı yok: modelin ad tahminleri yerel katalogdan çözülmüş sırasıyla) ve
`cumle-sorgu` (ad tahmini kapalı: özgün liste ve model sorgularının listeleri RRF ile, ürünün
`model.genislet` kaynaşmasıyla aynı). Model önerisi soru başına bir kez alınır (`--taze-model`
önbelleği atlar); taze mi önbellekten mi sayılır. Ağ ve model çağrıları Python denetim kancasıyla
(`sys.addaudithook`: `urllib.Request`, model CLI'ları Codex ve Claude, öteki süreçler: GitHub
CLI) sayılır; araç değişmez. Önerinin hangi aileden geldiği sayılır (`model_cevabi["aile"]`)."""

import contextlib
import copy
import functools
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import PurePath
from typing import Any

from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar.sinav import KAHIN, TABAN, WEB, model_acik

# (sorgu, model: açık mı, önceden alınmış öneri ya da çağıranın amacı) → `once_var_mi.tara` sonucu
Tara = Callable[[str, km.Model], dict[str, Any]]
KILIT = threading.Lock()
MODEL_CLI, SARICI = {"codex", "claude"}, {"sandbox-exec", "bwrap"}  # yalıtım sarıcısı
DURUM: dict[str, Any] = {"sayac": None, "kanca": False}  # açık sayaç; kanca bir kez kurulur


def _kanca(olay: str, arg: tuple[Any, ...]) -> None:
    """Denetim olayı: HTTPS isteği ya da süreç başlatma."""
    if (sayac := DURUM["sayac"]) is None or olay not in ("urllib.Request", "subprocess.Popen"):
        return
    tur_ = "https" if olay == "urllib.Request" else _surec_turu(arg[1])
    with KILIT:
        sayac[tur_] += 1


def _surec_turu(argv: object) -> str:
    """Model CLI'ı (Codex doğrudan ya da `ocak` sarmalayıcısıyla; Claude, yalıtım sarıcısının
    içinde de) "model"; öteki süreç (tarama yolunda yalnız GitHub CLI) "surec"."""
    komut = [str(a) for a in argv] if isinstance(argv, list | tuple) else [str(argv)]
    adlar = [PurePath(a).name for a in komut] or [""]
    sarili = adlar[0] in SARICI and MODEL_CLI & set(adlar)  # sarıcının içindeki model CLI'ı
    return "model" if adlar[0] in MODEL_CLI or "mufettis-codex" in komut or sarili else "surec"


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
        self.bellek: dict[tuple[str, bool | str], dict[str, Any]] = {}
        self.modelli: dict[str, dict[str, Any]] = {}  # cümlenin son model açık sonucu (unutulmaz)
        self.oneriler: dict[str, dict[str, Any] | str] = {}  # öneri ya da düşme nedeni
        self.model_cevabi: dict[str, Any] = {"taze": 0, "onbellek": 0, "dustu": 0, "aile": {}}
        self.kahin: dict[tuple[str, str], dict[str, Any]] = {}  # kâhin kolu (unutulmaz)

    def sonuc(self, kip: str, metin: str, amac: dict[str, Any] | str | None = None) -> dict:
        """Kipin sonucu (`once_var_mi.tara` biçimi). Model açık kollar (ürün ve tabanlar) yalnız
        model yolunun açıldığı cümlede ayrıdır ve aynı öneriyi kullanır (soru başına bir çağrı;
        düştüyse kol `model` notuyla boş döner); kısa metinde ürün de modele sormaz. Kâhin kolu
        sorunun insan yazımı amacını çağıranın amacı yolundan verir (kendi model çağrısıyla)."""
        if kip == KAHIN and amac is not None:
            return self._kahin(metin, amac)
        if not (km.cumle_mi(metin) and model_acik(kip)):
            return self._tara(metin, False)
        o = self._oneri(metin)
        if isinstance(o, str):
            bos = _bos({}) | {"model": o}
            if kip not in TABAN:  # ürün kolu: model durumu sayılır
                self.modelli[metin] = bos
            return bos
        if kip == WEB:  # tam ürün + web, aynı öneriyle (aile `LONCA_WEB`, yoksa oto)
            if (metin, WEB) not in self.bellek:
                self.bellek[(metin, WEB)] = self.tara(metin, km.Hazir(o, None, False, "oto"))
            return self.bellek[(metin, WEB)]
        if kip not in TABAN:
            return self._tara(metin, True, o)
        return self._yalniz_ad(metin, o) if kip == "cumle-ad" else self._yalniz_sorgu(metin, o)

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

    def _tara(self, metin: str, acik: bool, oneri: dict[str, Any] | None = None) -> dict[str, Any]:
        if (metin, acik) not in self.bellek:
            self.bellek[(metin, acik)] = self.tara(metin, oneri if acik and oneri else acik)
            if acik:
                self.modelli[metin] = self.bellek[(metin, acik)]
        return self.bellek[(metin, acik)]

    def _kahin(self, metin: str, amac: dict[str, Any] | str) -> dict[str, Any]:
        if isinstance(amac, str):  # biçim dışı amaç (`sinav._amaclar`): ölçülemez
            return _bos({"amac": amac})
        anahtar = (metin, repr(sorted(amac.items())))
        if anahtar not in self.kahin:
            self.kahin[anahtar] = self.tara(metin, km.Hazir(None, amac, False))
        return self.kahin[anahtar]

    def _oneri(self, metin: str) -> dict[str, Any] | str:
        if metin not in self.oneriler:
            once = self.sayac["model"]
            try:
                cevap = km.oneri(metin, taze=self.taze)
                self.oneriler[metin] = cevap.veri
                self.model_cevabi["taze" if self.sayac["model"] > once else "onbellek"] += 1
                aile = self.model_cevabi["aile"]
                aile[cevap.aile] = aile.get(cevap.aile, 0) + 1
            except km.ModelYok as yok:
                self.oneriler[metin] = f"model yolu kullanılamadı: {yok}"
                self.model_cevabi["dustu"] += 1
        return self.oneriler[metin]

    def _yalniz_ad(self, metin: str, o: dict[str, Any]) -> dict[str, Any]:
        """Arama hattı yok: ad tahminleri, katalogda çözülen sırayla (ürünle aynı çözüm)."""
        sozluk = kk.sozluk()
        kumeler = [k for q in (metin, *o["queries"]) for k in siralama.kumeler(q, sozluk)]
        try:
            adlar = km.amac.ad_coz(o["names"], kumeler, "must" in o)  # ürünle aynı çözüm
        except Uygulanamaz as yok:  # katalog yok: taban ölçülemez
            return _bos({"katalog": str(yok)[:120]})
        return _bos({}) | {"adaylar": adlar, "bakilan_kaynaklar": ["model-ad"]}

    def _yalniz_sorgu(self, metin: str, o: dict[str, Any]) -> dict[str, Any]:
        """Ad tahmini kapalı: özgün liste (yarım oy) ve model sorgularının listeleri RRF ile."""
        isler = [functools.partial(self._tara, q, False) for q in o["queries"]]
        ekler = [copy.deepcopy(e.result()) for e in kk.eszamanli(isler)]
        sonuc = copy.deepcopy(self._tara(metin, False))
        kt.birlestir(sonuc, ekler)
        sonuc["adaylar"] = siralama.kaynastir(sonuc["adaylar"], [e["adaylar"] for e in ekler], [])
        kt.bulunamayani_cikar(sonuc)  # ürünle aynı süzme (`model.genislet`)
        return sonuc


def _bos(taranamadi: dict[str, str]) -> dict[str, Any]:
    return {"adaylar": [], "taranamadi": taranamadi, "bakilan_kaynaklar": [], "uygulanamaz": {},
            "model": ""}  # fmt: skip
