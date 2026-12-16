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

SURUM, SURE, IKINCI_SURE = "1", 45, 120
ANAHTAR, BAGDASTIRICI, MODEL = "LONCA_DENEY_HAKEM", "LONCA_HAKEM", "LONCA_HAKEM_MODEL"
Sorucu = Callable[[str], dict]
TERS = {"codex": "claude", "claude": "codex"}
ARAYAN = "codex"  # belirtimi ve sorguları üreten model adımının ailesi (`model_cagri.codex_sor`)
IKINCI_ADAY = 5  # ikinci bakışta en çok bu kadar işi kanıtlı aday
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


def degerlendir(sonuc: dict[str, Any], sor: Sorucu | None = None, derin: bool = False) -> None:
    """Sonucun adaylarını hakeme sorar, etiketler, yeniden sıralar; özet `sonuc["hakem"]`.
    `derin` (`--derin`): ilk hükümden sonra ikinci bakış (`ikinci_bakis`)."""
    if not sonuc.get("amac"):
        sonuc["hakem"] = {"hukum": None, "neden": "amaç belirtimi yok"}
        return
    is_varsayim = any(v["alan"] == "is" for v in sonuc.get("varsayimlar") or [])
    kosul = [kh.is_kosulu(sonuc["amac"], sonuc["aranan"], is_varsayim)]
    kosul += kam.kosullar(sonuc["amac"])
    web = sonuc.get("web") or {}
    adlar, ad_okunamadi, ad_denenen = ad_tahminleri(sonuc)
    web_adlari = [w["ad"] for w in web.get("adaylar", [])[:WEB_HAVUZ]]
    ekler = [*sonuc.get("dizin_komsu", []), *sonuc.get("kanal_havuz", [])]  # `kucuk.havuza`
    havuz = kh.havuz(sonuc["adaylar"], [*adlar, *web_adlari, *ekler])
    okunamadi = readme_oku([a for _, a in havuz])
    istem = kh.istem(sonuc["amac"], kosul, havuz, sonuc["aranan"])
    aile, model, not_ = bagdastirici(web.get("aile"))
    try:
        veri, _ = mc.onbellekli(_soru(istem, aile, model), sor or sorucu(aile, model))
    except mc.ModelYok as yok:
        neden = f"hakem kullanılamadı ({aile}): {yok}" + (f"; {not_}" if not_ else "")
        sonuc["hakem"] = {"hukum": None, "neden": neden}
        return
    cevap = hukum.Cevap(veri, okunamadi, ad_okunamadi, ad_denenen)
    yargi = hukum.yargila(havuz, kosul, veri)
    bozuk = hukum.kapsam(sonuc, len(yargi[0]), len(havuz), cevap)
    notlar = [not_] if not_ else []
    if derin:
        ikinci = sor or sorucu(aile, model, IKINCI_SURE)
        yargi, notu = ikinci_bakis(sonuc, kosul, yargi, (f"{aile}\n{model}", ikinci))
        notlar.append(notu)
    sonuc["hakem"] = hukum.sonucla(sonuc, (havuz, kosul), yargi, bozuk)
    sonuc["hakem"] |= {"bagdastirici": f"{aile}/{model}", "butce_disi": butce.atlanan_sayisi(),
                       "notlar": notlar}  # fmt: skip


def _soru(istem: str, aile: str, model: str) -> mc.Soru:
    return mc.Soru(f"hakem{SURUM}\n{aile}\n{model}\n{istem}", istem, "kesif_hakem")


def ikinci_bakis(
    sonuc: dict[str, Any], kosul: list[kam.Kosul], yargi: hukum.Yargi, sorucu_: tuple[str, Sorucu]
) -> tuple[hukum.Yargi, str]:
    """İkinci bakış (yalnız `--derin`, I-406): işi kanıtlı ilk `IKINCI_ADAY` adayın bilinmeyen
    "girdi" zorunluları TEK ek hakem çağrısıyla (süre kutusu `IKINCI_SURE`), tam README'yle
    (`kh.odakli_readme`, aday başına en çok `kh.TAM_README` harf), ad karmasıyla karışık sırada
    sorulur; aynı alıntı kuralı, kanıtlı durum ezilmez. Kanıtlanan koşul ilk yargıyı
    günceller. Çağrı düşerse ilk yargı kalır; (yargı, not)."""
    etiketler, durumlar = yargi
    secilen = [a for a in sonuc["adaylar"]
               if etiketler.get(a["ad"], ("",))[0] == "is_kanitli"][:IKINCI_ADAY]  # fmt: skip
    sorulan = sorted({i for a in secilen for i in kh.girdi_zorunlu(kosul)
                      if durumlar[a["ad"]][i] == "unknown"})  # fmt: skip
    if not sorulan:
        return yargi, "ikinci bakış: doğrulanacak aday yok"
    alt = [kosul[i - 1] for i in sorulan]
    terim = {s for k in alt for s in k["metin"].casefold().split() if len(s) > 3}
    tam = [a | {"readme_hakem": kh.odakli_readme(_tam_readme(a), terim),
                "readme_azami": kh.TAM_README} for a in secilen]  # fmt: skip
    alt_havuz = kh.havuz(tam)  # ilk bakıştaki gibi ad karmasıyla, sıra bilgisi olmadan
    istem = kh.istem(sonuc["amac"], alt, alt_havuz, sonuc["aranan"])
    try:
        veri, _ = mc.onbellekli(_soru(istem, *sorucu_[0].split("\n")), sorucu_[1])
    except mc.ModelYok as yok:
        return yargi, f"ikinci bakış düştü ({yok}); ilk hüküm geçerli"
    kanitlanan = 0
    for oge in veri["items"]:
        if (a := dict(alt_havuz).get(oge["id"])) is None:
            continue
        for j, s in kh.dogrulanan(a, alt, oge["checks"]).items():
            if s != "unknown" and durumlar[a["ad"]][sorulan[j - 1]] == "unknown":
                durumlar[a["ad"]][sorulan[j - 1]], kanitlanan = s, kanitlanan + 1
        etiketler[a["ad"]] = kh.etiket(kosul, durumlar[a["ad"]])
    return (etiketler, durumlar), f"ikinci bakış: {len(tam)} aday, {kanitlanan} koşul kanıtlandı"


def _tam_readme(a: dict[str, Any]) -> str:
    """Adayın tam README'si (koşu içi tekil okuma); okunamazsa ilk bakıştaki giriş."""
    try:
        return kk.gh_oku(f"repos/{a['ad']}/readme", ham=True)
    except kk.HATA:
        return str(a.get("readme_hakem") or "")


def ad_tahminleri(sonuc: dict[str, Any]) -> tuple[list[str], int, int]:
    """(havuza girecek ad tahminleri, okunamayan, `repos/` ile denenip havuza girmeyen; kapsam
    paydası doğrulananı havuzda bir kez sayar): katalogda bulunanlar ve katalogda olmayan
    `sahip/ad` tahminlerinden GitHub'da var olanlar (`web_dogrula`; listeye "model" kaynağıyla
    eklenir). 404 uydurmadır, boşluk değildir; yalnız okunamayan sayılır."""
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
    return bulunan, sayac["okunamadi"], len(disarida) - len(dogru)  # doğrulanan havuzda sayılır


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


def sorucu(aile: str, model: str, sure: float | None = None) -> Sorucu:
    """Bağdaştırıcının tek soru işlevi (şema `kesif_hakem`); süre kutusu `sure`, verilmezse
    ailenin olağanı (ikinci bakış `IKINCI_SURE`)."""
    if aile == "codex":
        return functools.partial(mc.codex_sor, sema_adi="kesif_hakem", sure=sure or mc.ZAMAN_ASIMI)
    return functools.partial(claude_sor, model=model, sure=sure or SURE)


def claude_sor(istem: str, model: str, sure: float = SURE) -> dict:
    """Claude'a araçsız tek soru (tek kurulum `mc.claude_kosucu`; `ClaudeKosucu.goz`: araç
    çağrısı görülürse çıktı atılır); cevap yoksa `ModelYok` (yalnız hata sınıfı)."""
    with tempfile.TemporaryDirectory(prefix="kesif-hakem-") as dizin:
        kosucu = mc.claude_kosucu(Path(dizin), "", model, sure)
        cikti, olcu = kosucu.goz(istem, sema.oku("kesif_hakem"))
    if cikti is None:
        raise mc.ModelYok(f"claude: {str(olcu.get('hata') or 'cevap yok').split(':', 1)[0][:80]}")
    return cikti
