"""Keşifçi'nin model yolu (plan alanlar/kesif.md 2.6, S-139): uzun ihtiyaç cümlesi (terim sayısı
`siralama.UZUN`'dan çok) abonelikteki resmî Codex CLI'a tek çağrıyla sorulur (göz bağdaştırıcısı
`CodexGoz.sor`: boş geçici dizin, salt okur, `--ephemeral`, istem stdin'den yazılıp kapanır, en
küçük ortam, süre kutusu). Model en çok 3 kısa sorgu ve 8 araç adı verir; çıktı güvenilmeyen
veridir: şemayla (`omurga/sema/kesif_model.json`) doğrulanır, sorgular Keşifçi'nin kendi tarama
hattından geçer, ad tahmini yalnız yerel katalogda bulunan depoya çözülürse aday olur (model aday
uyduramaz). Listeler RRF (k = 10) ile kaynaşır (`siralama.kaynastir`). İsteme yalnız ihtiyaç
cümlesi girer. Cevap sorgu metnine göre kullanıcı önbelleğinde tutulur (depo dışı). Model yolu
kullanılamazsa (CLI yok, hata, süre doldu, `--modelsiz`, `LONCA_MODELSIZ`) araç modelsiz sürer ve
nedeni yazar."""

import contextlib
import functools
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif import paketler as kp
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
from omurga.kesif.kurallar import siralama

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
    """Uzun cümle: arama terimi `siralama.UZUN`'dan çok (kısa sorgu model görmez)."""
    return len(siralama.terimler(sorgu, kk.sozluk())[0]) > siralama.UZUN


def suz(veri: dict) -> dict:
    """Şemanın öğe kalıbına uymayan metin öğeleri (denetim karakteri, `:` ile GitHub niteleyicisi,
    boş ya da yalnız noktalama) koşudan önce düşer; öteki şema ihlali (tür, sayı, uzunluk) kalır
    ve şema cevabı reddeder."""
    if not isinstance(veri, dict):
        return veri
    suzulen = dict(veri)
    for alan in ("queries", "names"):
        kalip = re.compile(sema.oku("kesif_model")["properties"][alan]["items"]["pattern"])
        if isinstance(ogeler := veri.get(alan), list):
            suzulen[alan] = [o for o in ogeler if not isinstance(o, str) or kalip.search(o)]
    return suzulen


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
    """Önbellekteki öneri; yok, sembolik bağ, olağan dosya değil, okunamaz, bozuk ya da şema dışı
    (zehirli, eski) ise None (ıska: yeniden sorulur)."""
    try:
        if yol.is_symlink() or not yol.is_file():
            return None
        veri = json_oku(yol.read_text(encoding="utf-8"))
    except (Taranamadi, OSError, ValueError):
        return None
    return None if denetle(veri) else veri


def _onbellek_yaz(yol: Path, veri: dict) -> str:
    """Öneriyi atomik yazar: dizin 0700, aynı dizinde dışlayıcı (`O_EXCL`) geçici dosya, sonra
    `os.replace` (hedefteki sembolik bağ izlenmez, yerine dosya konur). Hata ölümcül değil: not."""
    gecici = None
    try:
        yol.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tanitici, ad = tempfile.mkstemp(dir=yol.parent, prefix=".yaz-", suffix=".tmp")
        gecici = Path(ad)
        with os.fdopen(tanitici, "w", encoding="utf-8") as dosya:
            dosya.write(json.dumps(veri, ensure_ascii=False))
        gecici.replace(yol)
    except OSError as hata:
        if gecici is not None:
            with contextlib.suppress(OSError):
                gecici.unlink()
        return f"önbellek yazılamadı ({type(hata).__name__})"
    return ""


def oneri(sorgu: str, sor: Callable[[str], dict] = _sor) -> tuple[dict, str]:
    """Sorgunun model önerisi {"queries", "names"} ve tanı notu (boş ya da "önbellek
    yazılamadı"): önce önbellek, yoksa tek model çağrısı."""
    if os.environ.get("LONCA_MODELSIZ"):
        raise ModelYok("kapalı (LONCA_MODELSIZ)")
    anahtar = hashlib.sha256(f"{SURUM}\n{sorgu}".encode()).hexdigest()[:32]
    yol = kp.onbellek_dizini() / "model" / f"{anahtar}.json"
    denetle = _denetleyici()
    if (veri := _onbellek_oku(yol, denetle)) is not None:
        return suz(veri), ""
    veri = suz(sor(ISTEM + sorgu))
    if denetle(veri):
        raise ModelYok("cevap şemaya uymuyor")
    return veri, _onbellek_yaz(yol, veri)


def genislet(sorgu: str, tara: Callable[[str], Sonuc], sor: Callable[[str], dict] = _sor) -> Sonuc:
    """Model yolu: özgün tarama ile model önerisi eşzamanlı; önerinin sorguları `tara`dan
    (eşzamanlı), adları katalogdan geçer; aday listesi özgünle RRF'le kaynaşır. Model
    kullanılamazsa özgün liste aynen döner, `sonuc["model"]` nedeni söyler."""
    kk.ilerle("model önerisi isteniyor (Codex)")
    with ThreadPoolExecutor(max_workers=2) as havuz:
        ozgun, onerisi = havuz.submit(tara, sorgu), havuz.submit(oneri, sorgu, sor)
    sonuc = ozgun.result()
    try:
        o, not_ = onerisi.result()
    except ModelYok as yok:
        sonuc["model"] = f"model yolu kullanılamadı: {yok}"
        return sonuc
    kk.ilerle(f"model sorguları taranıyor ({len(o['queries'])})")
    ekler = [e.result() for e in kk.eszamanli([functools.partial(tara, q) for q in o["queries"]])]
    try:
        sozluk = kk.sozluk()  # ad çakışmasında cümle ve model sorgularıyla örtüşen depo
        kumeler = [k for q in (sorgu, *o["queries"]) for k in siralama.kumeler(q, sozluk)]
        adlar = kc.ad_coz(o["names"], kumeler)
    except Uygulanamaz as yok:
        adlar, sonuc["uygulanamaz"]["model-ad"] = [], str(yok)[:120]
    for ek in ekler:  # önce birleşir: alt sorgunun canlı okumasındaki 404 de sayılır
        for ad, neden in ek["taranamadi"].items():
            sonuc["taranamadi"].setdefault(ad, neden)
    bulunan = {a["ad"].lower(): a for a in adlar}
    kc.katalogdan_doldur(bulunan, sonuc["taranamadi"])  # canlı okumada 404 dönen depo düşer
    adlar = list(bulunan.values())
    listeler = [e["adaylar"] for e in ekler]
    sonuc["adaylar"] = siralama.kaynastir(sonuc["adaylar"], listeler, adlar)
    komsu = [k for e in [sonuc, *ekler] for k in e.get("komsu", [])]
    sonuc["komsu"] = list(dict.fromkeys(komsu))  # alt sorguların komşuları da (tabloda kaynak)
    sonuc["bakilan_kaynaklar"].append("model")
    sonuc["model"] = (
        f"model yolu (codex): sorgular {'; '.join(o['queries']) or '-'}; ad tahmini "
        f"{len(adlar)}/{len(o['names'])} katalogda bulundu" + (f"; {not_}" if not_ else "")
    )
    return sonuc
