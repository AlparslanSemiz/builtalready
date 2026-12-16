"""Keşifçi hakemi (tur 10 T4; açma `LONCA_DENEY_HAKEM=1`, amaç belirtimini de açar): amaç
belirtimi olan sonuçta aday havuzu (`kurallar/hakem.havuz`) README girişleriyle tek model
çağrısında koşullara göre yargılanır; kurallar `kurallar/hakem.py`, hüküm `kurallar/hukum.py`.
Bağdaştırıcı `LONCA_HAKEM=codex|claude`; verilmezse arayanın tersi (web'i cevaplayan aile, web
yoksa belirtimi üreten Codex: yani Claude). Havuz web adaylarını da içerir (`WEB_HAVUZ`). Claude
yolu tek kurulumdan (`model_cagri.claude_kosucu`: bileşim koruyucusu) `claude -p` ARAÇSIZ (göz
kipi), ayar kaynağı ve oturum kalıcılığı kapalı, boş geçici dizinde, model `LONCA_HAKEM_MODEL`
(varsayılan sonnet), süre kutusu `SURE` sn. Cevap model önbelleğinde (istem, bağdaştırıcı ve
model karması). Hakem düşerse sıra değişmez, hüküm yok ve nedeni yazılır; sonucun tamlığı ve
çıkış kodu etkilenmez."""

import functools
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from omurga.kesif import butce, web_dogrula
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model_cagri as mc
from omurga.kesif import zengin as zg
from omurga.kesif._dis import sema
from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import hukum
from omurga.kesif.kurallar.temel import depo_mu, readme_girisi

SURUM, SURE = "1", 45
ANAHTAR, BAGDASTIRICI, MODEL = "LONCA_DENEY_HAKEM", "LONCA_HAKEM", "LONCA_HAKEM_MODEL"
Sorucu = Callable[[str], dict]
TERS = {"codex": "claude", "claude": "codex"}
ARAYAN = "codex"  # belirtimi ve sorguları üreten model adımının ailesi (`model_cagri.codex_sor`)
WEB_HAVUZ = 12  # web sırasının ilk bu kadarı havuzda (kaynaşmış listede gerilerde kalsa da)


def acik() -> bool:
    """Hakem deneyi açık mı."""
    return os.environ.get(ANAHTAR) == "1"


def bagdastirici(web_aile: str | None = None) -> tuple[str, str, str]:
    """(aile, model, not): açıkça verilen `LONCA_HAKEM` (codex | claude); yoksa arayanın tersi
    (arayan ve yargılayan ayrı model, I-407): arayan web'i cevaplayan aile, web yoksa belirtimi
    üreten model adımı (`ARAYAN`). Açık seçim arayanla aynıysa not düşer. Claude modeli
    `LONCA_HAKEM_MODEL` (varsayılan sonnet). Ters aile düşerse aynı aileye dönülmez."""
    arayan, secim = web_aile or ARAYAN, os.environ.get(BAGDASTIRICI)
    aile = secim if secim in TERS else TERS[arayan]
    not_ = f"arayan ve yargılayan aynı aile ({aile})" if aile == arayan else ""
    return aile, (os.environ.get(MODEL) or "sonnet") if aile == "claude" else "-", not_


def degerlendir(sonuc: dict[str, Any], sor: Sorucu | None = None) -> None:
    """Sonucun adaylarını hakeme sorar, etiketler, yeniden sıralar; özet `sonuc["hakem"]`."""
    if not sonuc.get("amac"):
        sonuc["hakem"] = {"hukum": None, "neden": "amaç belirtimi yok"}
        return
    is_varsayim = any(v["alan"] == "is" for v in sonuc.get("varsayimlar") or [])
    kosul = [kh.is_kosulu(sonuc["amac"], sonuc["aranan"], is_varsayim)]
    kosul += kam.kosullar(sonuc["amac"])
    web = sonuc.get("web") or {}
    adlar, ad_okunamadi, ad_denenen = ad_tahminleri(sonuc)
    havuz = kh.havuz(
        sonuc["adaylar"], [*adlar, *(w["ad"] for w in web.get("adaylar", [])[:WEB_HAVUZ])]
    )
    okunamadi = readme_oku([a for _, a in havuz])
    istem = kh.istem(sonuc["amac"], kosul, havuz, sonuc["aranan"])
    aile, model, not_ = bagdastirici(web.get("aile"))
    soru = mc.Soru(f"hakem{SURUM}\n{aile}\n{model}\n{istem}", istem, "kesif_hakem")
    try:
        veri, _ = mc.onbellekli(soru, sor or sorucu(aile, model))
    except mc.ModelYok as yok:
        neden = f"hakem kullanılamadı ({aile}): {yok}" + (f"; {not_}" if not_ else "")
        sonuc["hakem"] = {"hukum": None, "neden": neden}
        return
    cevap = hukum.Cevap(veri, okunamadi, ad_okunamadi, ad_denenen)
    sonuc["hakem"] = hukum.uygula(sonuc, havuz, kosul, cevap)
    sonuc["hakem"] |= {"bagdastirici": f"{aile}/{model}", "butce_disi": butce.atlanan_sayisi(),
                       "notlar": [not_] if not_ else []}  # fmt: skip


def ad_tahminleri(sonuc: dict[str, Any]) -> tuple[list[str], int, int]:
    """(havuza girecek ad tahminleri, okunamayan, `repos/` ile denenen): katalogda bulunanlar
    ve katalogda olmayan `sahip/ad` tahminlerinden GitHub'da var olanlar (`web_dogrula`; listeye
    "model" kaynağıyla eklenir). 404 uydurmadır, boşluk değildir; yalnız okunamayan sayılır."""
    tahmin = sonuc.get("ad_tahmini") or {}
    bulunan = list(tahmin.get("bulunan", []))
    gorulen = {a.lower() for a in bulunan} | {str(a["ad"]).lower() for a in sonuc["adaylar"]}
    disarida = [a for a in tahmin.get("verilen", []) if depo_mu(a) and a.lower() not in gorulen]
    if not disarida:
        return bulunan, 0, 0
    web_aday = [{"ad": a, "kayit": "github", "urller": [], "gerekce": ""} for a in disarida]
    dogru, sayac = web_dogrula.dogrula(web_aday)
    for w in dogru:
        sonuc["adaylar"].append(w["aday"] | {"kaynak": ["model"]})
        bulunan.append(w["ad"])
    return bulunan, sayac["okunamadi"], len(disarida)


def readme_oku(adaylar: list[dict[str, Any]]) -> int:
    """Havuzdaki depoların README girişi (`readme_hakem`, en çok `kh.README_AZAMI` harf;
    eşzamanlı, koşu içi tekil okuma). README'si olmayan (404) eksik sayılmaz; öteki hata sayısı
    döner (kapsam oranına girer, `kurallar/hukum.kapsam`)."""
    eksik = [a for a in adaylar if depo_mu(a["ad"]) and not a.get("readme_hakem")]
    oku = [functools.partial(kk.gh_oku, f"repos/{a['ad']}/readme", ham=True) for a in eksik]
    hata = 0
    for a, cevap in zip(eksik, kk.eszamanli(oku), strict=True):
        try:
            a["readme_hakem"] = readme_girisi(cevap.result(), kh.README_AZAMI)
        except kk.HATA as h:
            hata += not zg.bulunamadi(h)
    return hata


def sorucu(aile: str, model: str) -> Sorucu:
    """Bağdaştırıcının tek soru işlevi (şema `kesif_hakem`)."""
    if aile == "codex":
        return functools.partial(mc.codex_sor, sema_adi="kesif_hakem")
    return functools.partial(claude_sor, model=model)


def claude_sor(istem: str, model: str) -> dict:
    """Claude'a araçsız tek soru (tek kurulum `mc.claude_kosucu`; `ClaudeKosucu.goz`: araç
    çağrısı görülürse çıktı atılır); cevap yoksa `ModelYok` (yalnız hata sınıfı)."""
    with tempfile.TemporaryDirectory(prefix="kesif-hakem-") as dizin:
        kosucu = mc.claude_kosucu(Path(dizin), "", model, SURE)
        cikti, olcu = kosucu.goz(istem, sema.oku("kesif_hakem"))
    if cikti is None:
        raise mc.ModelYok(f"claude: {str(olcu.get('hata') or 'cevap yok').split(':', 1)[0][:80]}")
    return cikti
