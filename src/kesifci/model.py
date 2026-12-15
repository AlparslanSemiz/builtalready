"""Keşifçi'nin model yolu (plan alanlar/kesif.md 2.6, S-139): uzun ihtiyaç cümlesi (terim sayısı
`kesif_sira.UZUN`'dan çok) abonelikteki resmî Codex CLI'a tek çağrıyla sorulur (göz bağdaştırıcısı
`CodexGoz.sor`: boş geçici dizin, salt okur, `--ephemeral`, istem stdin'den yazılıp kapanır, en
küçük ortam, süre kutusu). Model en çok 3 kısa sorgu ve 8 araç adı verir; çıktı güvenilmeyen
veridir: şemayla (`omurga/sema/kesif_model.json`) doğrulanır, sorgular Keşifçi'nin kendi tarama
hattından geçer, ad tahmini yalnız yerel katalogda bulunan depoya çözülürse aday olur (model aday
uyduramaz). Listeler RRF (k = 10) ile kaynaşır (`kesif_sira.kaynastir`). İsteme yalnız ihtiyaç
cümlesi girer. Cevap sorgu metnine göre kullanıcı önbelleğinde tutulur (depo dışı). Model yolu
kullanılamazsa (CLI yok, hata, süre doldu, `--modelsiz`, `LONCA_MODELSIZ`) araç modelsiz sürer ve
nedeni yazar."""

import contextlib
import hashlib
import json
import os
from collections.abc import Callable
from typing import Any

from omurga import kesif_katalog as kc
from omurga import kesif_kaynaklari as kk
from omurga import kesif_paketler as kp
from omurga.ag import Taranamadi, Uygulanamaz, json_oku
from omurga.baglayicilar import sema
from omurga.baglayicilar.codex_cli import CodexGoz
from omurga.baglayicilar.surec import en_kucuk_ortam
from omurga.kurallar import kesif_sira

ISTEM = (  # deneyin istemi (scratch llm_sor.py), tek ihtiyaç için; değişince SURUM artar
    "For the software need below, return ONLY a JSON object (no prose, no code fence): "
    '{"queries": [up to 3 short search queries, 2-4 words each, in the vocabulary a tool\'s own '
    "GitHub description/topics would use: canonical category, technical mechanism, alternative "
    'reading], "names": [up to 8 existing open-source tool or library names that satisfy the '
    "need, best first]}. Do not use tools; answer from knowledge.\n\nNeed: "
)
SURUM, ZAMAN_ASIMI = "1", 180
Sonuc = dict[str, Any]


class ModelYok(Exception):
    """Model yolu bu koşuda kullanılamadı (neden iletide); araç modelsiz sürer."""


def cumle_mi(sorgu: str) -> bool:
    """Uzun cümle: arama terimi `kesif_sira.UZUN`'dan çok (kısa sorgu model görmez)."""
    return len(kesif_sira.terimler(sorgu, kk.sozluk())[0]) > kesif_sira.UZUN


def _sor(istem: str) -> dict:
    """Codex'e tek soru; cevap yoksa `ModelYok` (göz bağdaştırıcısının hata nedeniyle)."""
    olcum: list[dict] = []
    denetle = sema.denetleyici("kesif_model")
    goz = CodexGoz("codex", sema.oku("kesif_model"), denetle, en_kucuk_ortam(), olcum, ZAMAN_ASIMI)
    veri = goz.sor(istem)
    if veri is None:
        raise ModelYok(str(olcum[-1].get("hata", "cevap yok"))[:160])
    return veri


def oneri(sorgu: str, sor: Callable[[str], dict] = _sor) -> dict:
    """Sorgunun model önerisi {"queries", "names"}: önce önbellek, yoksa tek model çağrısı."""
    if os.environ.get("LONCA_MODELSIZ"):
        raise ModelYok("kapalı (LONCA_MODELSIZ)")
    anahtar = hashlib.sha256(f"{SURUM}\n{sorgu}".encode()).hexdigest()[:32]
    yol = kp.onbellek_dizini() / "model" / f"{anahtar}.json"
    denetle = sema.denetleyici("kesif_model")
    with contextlib.suppress(Taranamadi):  # yok ya da bozuk önbellek: yeniden sorulur
        veri = json_oku(yol.read_text(encoding="utf-8")) if yol.is_file() else None
        if veri is not None and not denetle(veri):
            return veri
    veri = sor(ISTEM + sorgu)
    if denetle(veri):
        raise ModelYok("cevap şemaya uymuyor")
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(veri, ensure_ascii=False), encoding="utf-8")
    return veri


def genislet(sonuc: Sonuc, tara: Callable[[str], Sonuc], sor: Callable[[str], dict] = _sor) -> None:
    """Model yolu: önerinin sorguları `tara`dan, adları katalogdan geçer; aday listesi özgünle
    RRF'le kaynaşır. Model kullanılamazsa liste aynen kalır, `sonuc["model"]` nedeni söyler."""
    try:
        o = oneri(sonuc["aranan"], sor)
    except ModelYok as yok:
        sonuc["model"] = f"model yolu kullanılamadı: {yok}"
        return
    ekler = [tara(q) for q in o["queries"]]
    try:
        adlar = kc.ad_coz(o["names"])
    except Uygulanamaz as yok:
        adlar, sonuc["uygulanamaz"]["model-ad"] = [], str(yok)[:120]
    kc.katalogdan_doldur({a["ad"].lower(): a for a in adlar}, sonuc["taranamadi"])
    for ek in ekler:
        for ad, neden in ek["taranamadi"].items():
            sonuc["taranamadi"].setdefault(ad, neden)
    listeler = [e["adaylar"] for e in ekler]
    sonuc["adaylar"] = kesif_sira.kaynastir(sonuc["adaylar"], listeler, adlar)
    sonuc["bakilan_kaynaklar"].append("model")
    sonuc["model"] = (
        f"model yolu (codex): sorgular {'; '.join(o['queries']) or '-'}; ad tahmini "
        f"{len(adlar)}/{len(o['names'])} katalogda bulundu"
    )
