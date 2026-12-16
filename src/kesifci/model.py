"""Keşifçi'nin model yolu (plan alanlar/kesif.md 2.6, S-139): uzun ihtiyaç cümlesi (terim sayısı
`siralama.UZUN`'dan çok) abonelikteki resmî Codex CLI'a tek çağrıyla sorulur (göz bağdaştırıcısı
`CodexGoz.sor`: boş geçici dizin, salt okur, `--ephemeral`, istem stdin'den yazılıp kapanır, en
küçük ortam, süre kutusu); Codex düşerse (ör. kullanım sınırı) aynı istem araçsız Claude'a
(`aile.py`; önbellek anahtarı aileyi taşır, bir ailenin taze cevabı varsa öteki sorulmaz). Model
en çok 3 kısa sorgu ve 8 araç adı verir; çıktı güvenilmeyen veridir: şemayla
(`omurga/sema/kesif_model.json`) doğrulanır, sorgular Keşifçi'nin kendi tarama hattından geçer, ad
tahmini yalnız yerel katalogda bulunan depoya çözülürse aday olur (model aday uyduramaz). Listeler
RRF (k = 10) ile kaynaşır (`siralama.kaynastir`). İsteme yalnız ihtiyaç cümlesi girer. Cevap sorgu
metnine göre kullanıcı önbelleğinde tutulur (depo dışı; `TAZELIK`'ten eskisi yeniden sorulur;
sınavda `--taze-model` önbelleği atlar). Model yolu kullanılamazsa (CLI yok, hata, süre doldu,
`--modelsiz`, `LONCA_MODELSIZ`) araç modelsiz sürer ve nedeni yazar."""

import functools
import os
from collections.abc import Callable
from concurrent.futures import Future, wait
from typing import Any, NamedTuple

from omurga.kesif import aile, amac, butce
from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model_cagri as mc
from omurga.kesif import zengin as zg
from omurga.kesif._dis import (
    Uygulanamaz,
)
from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import kosul, siralama
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.model_cagri import ZAMAN_ASIMI, Cevap, ModelYok, Soru

ISTEM = (  # deneyin istemi (scratch llm_sor.py), tek ihtiyaç için; değişince SURUM artar
    "For the software need below, return ONLY a JSON object (no prose, no code fence): "
    '{"queries": [up to 3 short search queries, 2-4 words each, in the vocabulary a tool\'s own '
    "GitHub description/topics would use: canonical category, technical mechanism, alternative "
    'reading], "names": [up to 8 existing open-source tool or library names that satisfy the '
    "need, best first]}. Do not use tools; answer from knowledge.\n\nNeed: "
)
SURUM = "1"
BEKLEME_ARALIGI = 10  # saniye: model beklenirken ilerleme satırı aralığı
Sonuc = dict[str, Any]


def cumle_mi(sorgu: str) -> bool:
    """Uzun cümle: arama terimi `siralama.UZUN`'dan çok (kısa sorgu model görmez). Deney P2
    (`acik("DIL")`): Türkçe ya da olumsuz koşullu kısa sorgu da (sözlük yalnız İngilizce)."""
    if acik("DIL") and (kosul.turkce_mi(sorgu) or kosul.kosullu_mu(sorgu)):
        return True
    return len(siralama.terimler(sorgu, kk.sozluk())[0]) > siralama.UZUN


def acik(parca: str) -> bool:
    """Deney parçası açık mı (`LONCA_DENEY_<PARCA>=1`; T10: AMAC, DIL, HAKEM). Ölçülerek alınır."""
    return os.environ.get(f"LONCA_DENEY_{parca}") == "1"


def oneri(
    sorgu: str, sor: Callable[[str], dict] | None = None, taze: bool = False,
    girdi: kam.Amac | None = None,
) -> Cevap:  # fmt: skip
    """Sorgunun model önerisi {"queries", "names"}, tanı notu, cevap veren aile ve düşenler
    (`model_cagri.ailece`: Codex, düşerse Claude; verilen `sor` yalnız ilk aile). Amaç belirtimi
    açıkken (`amac.acik` ya da çağıranın amacı `girdi`) aynı tek çağrı belirtimi de verir
    (şema `kesif_amac`; çağıranın amacı istemde)."""
    if girdi is None and not amac.acik():
        soru = Soru(f"{SURUM}\n{sorgu}", ISTEM + sorgu, "kesif_model")
    else:
        istem = amac.istem(sorgu, girdi)
        soru = Soru(f"amac{amac.SURUM}\n{istem}", istem, "kesif_amac")
    aileler = aile.sirali("oneri")

    def sorucu(a: str) -> Callable[[str], dict]:
        return sor or mc.sorucu(a, soru.sema, ZAMAN_ASIMI)

    sira = aileler[:1] if sor else aileler
    return mc.ailece(sira, functools.partial(mc.aile_sorusu, soru), sorucu, taze)


def _alt_sorgular(
    sorgular: list[str], tara: Callable[[str], Sonuc], taranamadi: dict[str, str]
) -> list[Sonuc]:
    """Model sorgularının taraması (eşzamanlı); tek alt sorgunun hatası model yolunu düşürmez."""
    ekler = []
    gelecekler = kk.eszamanli([functools.partial(tara, q) for q in sorgular])
    for q, ek in zip(sorgular, gelecekler, strict=True):
        try:
            ekler.append(ek.result())
        except kk.HATA as hata:
            taranamadi[f"model-sorgu ({q[:40]})"] = kk.neden(hata)
    return ekler


def _ozgun_ve_oneri(
    sorgu: str,
    tara: Callable[[str], Sonuc],
    sor: Callable[[str], dict] | None,
    verilen: dict | None,
) -> tuple[Sonuc, Future[Cevap]]:
    """Özgün tarama ile model önerisi eşzamanlı (`verilen` öneri varsa model çağrılmaz); öneri
    beklenirken her `BEKLEME_ARALIGI` sn stderr'e ilerleme satırı (süre kutusu `ZAMAN_ASIMI`)."""
    if verilen is None:
        kk.ilerle("model önerisi isteniyor (Codex, düşerse Claude)")
    with kk.havuz(2) as havuz:
        ozgun = havuz.submit(tara, sorgu)
        onerisi = havuz.submit(oneri, sorgu, sor) if verilen is None else _hazir(verilen)
        sonuc = ozgun.result()
        _bekle(onerisi)
    return sonuc, onerisi


def _bekle(onerisi: Future[Cevap]) -> None:
    while not wait([onerisi], timeout=BEKLEME_ARALIGI).done:
        kk.ilerle(f"model cevabı bekleniyor (aile başına süre kutusu {ZAMAN_ASIMI} sn)")


class Hazir(NamedTuple):
    """Genişletmeye dışarıdan gelen: önceden alınmış öneri (sınavda bütün kollar aynı öneriyle),
    çağıranın amacı (`--amac`, `--ihtiyac-json`; sınavın kâhin kolu) ve istenen web ailesi."""

    oneri: dict | None = None
    girdi: kam.Amac | None = None
    kapali: bool = False  # model yolu kapalı (`--modelsiz`); çağıranın amacı yine geçerli
    web: str | None = None  # web üreticisi ailesi (`--derin`: oto; sınavın web kolu)
    derin: bool = False  # `--derin`: hakemin ikinci bakışı

    @classmethod
    def kur(cls, model: "Model") -> "Hazir":
        """`tara`nın `model` argümanından: açık, kapalı, önceden alınmış öneri ya da `Hazir`."""
        if isinstance(model, Hazir):
            return model
        return cls(model if isinstance(model, dict) else None, None, not model)


Model = bool | dict[str, Any] | Hazir  # tarama: model açık mı, önceden alınmış öneri ya da hazır


def _amacli(
    sorgu: str, tara: Callable[[str], Sonuc], sor: Callable[[str], dict] | None, on: Hazir
) -> tuple[Sonuc, Future[Cevap]]:
    """Amaç belirtimi açıkken önce öneri (belirtimle), sonra istenmeyenleri ayıklanmış cümlenin
    taraması: istenmeyen hiçbir arama sorgusuna girmez; `aranan` özgün cümle kalır."""
    if on.oneri is not None:
        onerisi = _hazir(on.oneri)
    else:
        kk.ilerle("model önerisi isteniyor (amaç belirtimi; Codex, düşerse Claude)")
        with kk.havuz(1) as havuz:
            onerisi = havuz.submit(oneri, sorgu, sor, False, on.girdi)
            _bekle(onerisi)
    try:
        o: dict | None = onerisi.result().veri
    except ModelYok:
        o = None
    metin = amac.aranacak(sorgu, kam.birlestir(o, on.girdi))
    return tara(metin) | {"aranan": sorgu}, onerisi


def _ad_tahmini(sorgu: str, o: dict, sonuc: Sonuc, amacli: bool) -> list:
    """Ad tahminlerinin katalogda çözülenleri; katalog yoksa not (`uygulanamaz`)."""
    try:
        sozluk = kk.sozluk()  # ad çakışmasında cümle ve model sorgularıyla örtüşen depo
        kumeler = [k for q in (sorgu, *o["queries"]) for k in siralama.kumeler(q, sozluk)]
        return amac.ad_coz(o["names"], kumeler, amacli)
    except Uygulanamaz as yok:
        sonuc["uygulanamaz"]["model-ad"] = str(yok)[:120]
        return []


def _hazir(verilen: dict) -> Future[Cevap]:
    """Önceden alınmış öneri (aile bilinmez: `modeller`e yazılmaz)."""
    gelecek: Future[Cevap] = Future()
    gelecek.set_result(Cevap(verilen, "", "", []))
    return gelecek


def genislet(
    sorgu: str, tara: Callable[[str], Sonuc], sor: Callable[[str], dict] | None = None,
    on: Hazir | None = None,
) -> Sonuc:  # fmt: skip
    """Model yolu: özgün tarama ile model önerisi eşzamanlı (`on.oneri`: önceden alınmış öneri);
    önerinin sorguları `tara`dan (eşzamanlı), adları katalogdan geçer; aday listesi özgünle
    RRF'le kaynaşır. Amaç belirtimi açıkken (`amac.acik` ya da çağıranın amacı `on.girdi`) önce
    öneri, sonra istenmeyensiz tarama (`_amacli`). Model kullanılamazsa özgün liste aynen döner,
    `sonuc["model"]` nedeni söyler."""
    on = on or Hazir()
    amacli = on.girdi is not None or amac.acik()
    if amacli:
        sonuc, onerisi = _amacli(sorgu, tara, sor, on)
    else:
        sonuc, onerisi = _ozgun_ve_oneri(sorgu, tara, sor, on.oneri)
    try:
        o, not_, aile_, dusen = onerisi.result()
    except ModelYok as yok:
        return _dustu(sonuc, str(yok), on.girdi)
    o = amac.yaz(sonuc, kam.birlestir(o, on.girdi), on.girdi) if amacli else o
    kk.ilerle(f"model sorguları taranıyor ({len(o['queries'])})")
    with butce.alt_sorgular(o["queries"]):  # bütçe ve tek zenginleştirme deneyi (A1, A1b)
        ekler = _alt_sorgular(o["queries"], tara, sonuc["taranamadi"])
    adlar = _ad_tahmini(sorgu, o, sonuc, amacli)
    kt.birlestir(sonuc, ekler)  # önce birleşir: alt sorgunun canlı okumasındaki 404 de sayılır
    bulunan = {a["ad"].lower(): a for a in adlar}
    kc.katalogdan_doldur(bulunan, kt.bulunamayan(sonuc))  # canlı okumada 404 dönen depo düşer
    adlar = list(bulunan.values())
    listeler = [e["adaylar"] for e in ekler]
    sonuc["adaylar"] = siralama.kaynastir(sonuc["adaylar"], listeler, adlar)
    kt.bulunamayani_cikar(sonuc)  # özgünde okunmamış, alt sorguda 404 dönen depo da çıkar
    if butce.tek_zengin():  # deney A1b: alt sorgular hafifti, ecosyste.ms birleşimde bir kez
        zg.ekosistem(sonuc["adaylar"], sonuc["taranamadi"])
    if amacli:  # hakem: modelin kendi ad tahminleri de yargılanır
        sonuc["ad_tahmini"] = {"verilen": o["names"], "bulunan": [a["ad"] for a in adlar]}
    _kapanis(sonuc, ekler, o, (len(adlar), not_, aile_, dusen))
    return sonuc


def _dustu(sonuc: Sonuc, neden: str, girdi: kam.Amac | None) -> Sonuc:
    """Model yolu düştü: neden notta ve `modeller`de (kapatılması düşme değil); çağıranın amacı
    yine geçerli."""
    sonuc["model"] = f"model yolu kullanılamadı: {neden}"
    if not neden.startswith("kapalı"):
        aile.kaydet(sonuc, "oneri", "-", [neden])
    if girdi is not None:
        amac.yaz(sonuc, kam.birlestir(None, girdi), girdi)
    return sonuc


def _kapanis(
    sonuc: Sonuc, ekler: list[Sonuc], o: dict, ek: tuple[int, str, str, list[str]]
) -> None:
    """Alt sorguların komşuları, bakılan kaynak, model notu (cevap veren aileyle) ve `modeller`
    (önceden alınmış öneride aile bilinmez: yazılmaz)."""
    bulunan, not_, aile_, dusen = ek
    if aile_:
        aile.kaydet(sonuc, "oneri", aile_, dusen)
    aile_ = aile_ or "codex"
    komsu = [k for e in [sonuc, *ekler] for k in e.get("komsu", [])]
    sonuc["komsu"] = list(dict.fromkeys(komsu))  # alt sorguların komşuları da (tabloda kaynak)
    sonuc["bakilan_kaynaklar"].append("model")
    sonuc["model"] = (
        f"model yolu ({aile_}): sorgular {'; '.join(o['queries']) or '-'}; ad tahmini "
        f"{bulunan}/{len(o['names'])} katalogda bulundu" + (f"; {not_}" if not_ else "")
    )
