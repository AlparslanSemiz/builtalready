"""Keşifçi'nin model yolu (plan alanlar/kesif.md 2.6, S-139): uzun ihtiyaç cümlesi (terim sayısı
`siralama.UZUN`'dan çok) abonelikteki resmî Codex CLI'a tek çağrıyla sorulur (göz bağdaştırıcısı
`CodexGoz.sor`: boş geçici dizin, salt okur, `--ephemeral`, istem stdin'den yazılıp kapanır, en
küçük ortam, süre kutusu). Model en çok 3 kısa sorgu ve 8 araç adı verir; çıktı güvenilmeyen
veridir: şemayla (`omurga/sema/kesif_model.json`) doğrulanır, sorgular Keşifçi'nin kendi tarama
hattından geçer, ad tahmini yalnız yerel katalogda bulunan depoya çözülürse aday olur (model aday
uyduramaz). Listeler RRF (k = 10) ile kaynaşır (`siralama.kaynastir`). İsteme yalnız ihtiyaç
cümlesi girer. Cevap sorgu metnine göre kullanıcı önbelleğinde tutulur (depo dışı; `TAZELIK`'ten
eskisi yeniden sorulur; sınavda `--taze-model` önbelleği atlar). Model yolu
kullanılamazsa (CLI yok, hata, süre doldu, `--modelsiz`, `LONCA_MODELSIZ`) araç modelsiz sürer ve
nedeni yazar."""

import functools
import hashlib
import json
import os
import re
from collections.abc import Callable
from concurrent.futures import Future, wait
from pathlib import Path
from typing import Any

from omurga.kesif import butce, onbellek
from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif import paketler as kp
from omurga.kesif import zengin as zg
from omurga.kesif._dis import (
    CodexGoz,
    Taranamadi,
    Uygulanamaz,
    bilesim,
    en_kucuk_ortam,
    json_oku,
    sema,
    toml_oku,
)
from omurga.kesif.kurallar import kosul, siralama
from omurga.kesif.kurallar import tablo as kt

ISTEM = (  # deneyin istemi (scratch llm_sor.py), tek ihtiyaç için; değişince SURUM artar
    "For the software need below, return ONLY a JSON object (no prose, no code fence): "
    '{"queries": [up to 3 short search queries, 2-4 words each, in the vocabulary a tool\'s own '
    "GitHub description/topics would use: canonical category, technical mechanism, alternative "
    'reading], "names": [up to 8 existing open-source tool or library names that satisfy the '
    "need, best first]}. Do not use tools; answer from knowledge.\n\nNeed: "
)
SURUM, ZAMAN_ASIMI = "1", 60  # süre kutusu (sn): cümle sorgusu ≤ 60 sn hedefi
BEKLEME_ARALIGI = 10  # saniye: model beklenirken ilerleme satırı aralığı
TAZELIK = 30 * 24 * 3600  # saniye: daha eski önbellek kaydı ıskadır (model yeniden sorulur)
Sonuc = dict[str, Any]
Model = bool | dict[str, Any]  # tarama: model yolu açık mı ya da önceden alınmış öneri (sınav)


class ModelYok(Exception):
    """Model yolu bu koşuda kullanılamadı (neden iletide); araç modelsiz sürer."""


def cumle_mi(sorgu: str) -> bool:
    """Uzun cümle: arama terimi `siralama.UZUN`'dan çok (kısa sorgu model görmez). Deney P2
    (`acik("DIL")`): Türkçe ya da olumsuz koşullu kısa sorgu da (sözlük yalnız İngilizce)."""
    if acik("DIL") and (kosul.turkce_mi(sorgu) or kosul.kosullu_mu(sorgu)):
        return True
    return len(siralama.terimler(sorgu, kk.sozluk())[0]) > siralama.UZUN


def acik(parca: str) -> bool:
    """Deney parçası açık mı (`LONCA_DENEY_<PARCA>=1`; T10: AMAC, DIL, HAKEM). Ölçülerek alınır."""
    return os.environ.get(f"LONCA_DENEY_{parca}") == "1"


def suz(veri: dict) -> dict:
    """Şemanın öğe kalıbına uymayan ya da harf veya rakam (Unicode: "çığ" da) taşımayan metin
    öğeleri (denetim karakteri, `:` ile GitHub niteleyicisi, boş ya da yalnız noktalama veya
    simge) koşudan önce düşer; öteki şema ihlali (tür, sayı, uzunluk) kalır ve şema cevabı
    reddeder."""
    if not isinstance(veri, dict):
        return veri
    suzulen = dict(veri)
    for alan in ("queries", "names"):
        kalip = re.compile(sema.oku("kesif_model")["properties"][alan]["items"]["pattern"])
        if isinstance(ogeler := veri.get(alan), list):
            suzulen[alan] = [o for o in ogeler if not isinstance(o, str) or _gecerli(o, kalip)]
    return suzulen


def _gecerli(oge: str, kalip: re.Pattern[str]) -> bool:
    """Öğe şema kalıbına uyar ve en az bir Unicode harf ya da rakam taşır."""
    return bool(kalip.search(oge)) and any(h.isalnum() for h in oge)


def _denetleyici() -> Callable[[dict], list[str]]:
    """Süzülmüş cevabın şema sorunları (göz, önbellek ve `oneri` aynı kuralı görür)."""
    denetle = sema.denetleyici("kesif_model")
    return lambda veri: denetle(suz(veri))


def _sor(istem: str) -> dict:
    """Codex'e tek soru; cevap yoksa `ModelYok` (göz bağdaştırıcısının hata nedeniyle)."""
    olcum: list[dict] = []
    sarmalayici = bilesim.codex_sarmalayici(toml_oku("omurga/ayar.toml"))
    goz = CodexGoz(
        "codex", sema.oku("kesif_model"), _denetleyici(), en_kucuk_ortam(), olcum, ZAMAN_ASIMI,
        sarmalayici=sarmalayici,
    )  # fmt: skip
    veri = goz.sor(istem)
    if veri is None:  # ham hata (stderr) tabloya girmez: yalnız sınıfı ("codex 3", "süre ...")
        raise ModelYok(str(olcum[-1].get("hata", "cevap yok")).split(":", 1)[0][:80])
    return veri


def _onbellek_oku(yol: Path, denetle: Callable[[dict], list[str]]) -> dict | None:
    """Önbellekteki öneri (`onbellek.oku`: bağ izlenmez); `TAZELIK`'ten eski kayıt ıskadır; bozuk
    ya da şema dışı (zehirli, eski) kayıt silinir ve ıska sayılır (yeniden sorulur)."""

    def gecerli(metin: str) -> bool:
        try:
            return not denetle(json_oku(metin))
        except Taranamadi:
            return False

    kayit = onbellek.oku(yol, TAZELIK, gecerli)
    return None if kayit is None else json_oku(kayit[0])


def oneri(sorgu: str, sor: Callable[[str], dict] = _sor, taze: bool = False) -> tuple[dict, str]:
    """Sorgunun model önerisi {"queries", "names"} ve tanı notu (boş ya da "önbellek
    yazılamadı"): önce önbellek (`taze` atlar, cevap yine yazılır), yoksa tek model çağrısı."""
    if os.environ.get("LONCA_MODELSIZ"):
        raise ModelYok("kapalı (LONCA_MODELSIZ)")
    anahtar = hashlib.sha256(f"{SURUM}\n{sorgu}".encode()).hexdigest()[:32]
    yol = kp.onbellek_dizini() / "model" / f"{anahtar}.json"
    denetle = _denetleyici()
    if not taze and (veri := _onbellek_oku(yol, denetle)) is not None:
        return suz(veri), ""
    veri = suz(sor(ISTEM + sorgu))
    if denetle(veri):
        raise ModelYok("cevap şemaya uymuyor")
    return veri, onbellek.yaz(yol, json.dumps(veri, ensure_ascii=False))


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
    sorgu: str, tara: Callable[[str], Sonuc], sor: Callable[[str], dict], verilen: dict | None
) -> tuple[Sonuc, Future[tuple[dict, str]]]:
    """Özgün tarama ile model önerisi eşzamanlı (`verilen` öneri varsa model çağrılmaz); öneri
    beklenirken her `BEKLEME_ARALIGI` sn stderr'e ilerleme satırı (süre kutusu `ZAMAN_ASIMI`)."""
    if verilen is None:
        kk.ilerle("model önerisi isteniyor (Codex)")
    with kk.havuz(2) as havuz:
        ozgun = havuz.submit(tara, sorgu)
        onerisi = havuz.submit(oneri, sorgu, sor) if verilen is None else _hazir((verilen, ""))
        sonuc = ozgun.result()
        while not wait([onerisi], timeout=BEKLEME_ARALIGI).done:
            kk.ilerle(f"model cevabı bekleniyor (Codex, süre kutusu {ZAMAN_ASIMI} sn)")
    return sonuc, onerisi


def _hazir(deger: tuple[dict, str]) -> Future[tuple[dict, str]]:
    gelecek: Future[tuple[dict, str]] = Future()
    gelecek.set_result(deger)
    return gelecek


def genislet(
    sorgu: str,
    tara: Callable[[str], Sonuc],
    sor: Callable[[str], dict] = _sor,
    verilen: dict | None = None,
) -> Sonuc:
    """Model yolu: özgün tarama ile model önerisi eşzamanlı (`verilen`: önceden alınmış öneri,
    sınavda bütün kollar aynı öneriyle); önerinin sorguları `tara`dan (eşzamanlı), adları
    katalogdan geçer; aday listesi özgünle RRF'le kaynaşır. Model kullanılamazsa özgün liste aynen
    döner, `sonuc["model"]` nedeni söyler."""
    sonuc, onerisi = _ozgun_ve_oneri(sorgu, tara, sor, verilen)
    try:
        o, not_ = onerisi.result()
    except ModelYok as yok:
        sonuc["model"] = f"model yolu kullanılamadı: {yok}"
        return sonuc
    kk.ilerle(f"model sorguları taranıyor ({len(o['queries'])})")
    with butce.alt_sorgular(o["queries"]):  # bütçe ve tek zenginleştirme deneyi (A1, A1b)
        ekler = _alt_sorgular(o["queries"], tara, sonuc["taranamadi"])
    try:
        sozluk = kk.sozluk()  # ad çakışmasında cümle ve model sorgularıyla örtüşen depo
        kumeler = [k for q in (sorgu, *o["queries"]) for k in siralama.kumeler(q, sozluk)]
        adlar = kc.ad_coz(o["names"], kumeler)
    except Uygulanamaz as yok:
        adlar, sonuc["uygulanamaz"]["model-ad"] = [], str(yok)[:120]
    kt.birlestir(sonuc, ekler)  # önce birleşir: alt sorgunun canlı okumasındaki 404 de sayılır
    bulunan = {a["ad"].lower(): a for a in adlar}
    kc.katalogdan_doldur(bulunan, kt.bulunamayan(sonuc))  # canlı okumada 404 dönen depo düşer
    adlar = list(bulunan.values())
    listeler = [e["adaylar"] for e in ekler]
    sonuc["adaylar"] = siralama.kaynastir(sonuc["adaylar"], listeler, adlar)
    kt.bulunamayani_cikar(sonuc)  # özgünde okunmamış, alt sorguda 404 dönen depo da çıkar
    if butce.tek_zengin():  # deney A1b: alt sorgular hafifti, ecosyste.ms birleşimde bir kez
        zg.ekosistem(sonuc["adaylar"], sonuc["taranamadi"])
    komsu = [k for e in [sonuc, *ekler] for k in e.get("komsu", [])]
    sonuc["komsu"] = list(dict.fromkeys(komsu))  # alt sorguların komşuları da (tabloda kaynak)
    sonuc["bakilan_kaynaklar"].append("model")
    sonuc["model"] = (
        f"model yolu (codex): sorgular {'; '.join(o['queries']) or '-'}; ad tahmini "
        f"{len(adlar)}/{len(o['names'])} katalogda bulundu" + (f"; {not_}" if not_ else "")
    )
    return sonuc
