"""Keşifçi hakemi (derin koşuda açık; seçim `amac.acik`, amaç belirtimiyle birlikte): amaç
belirtimi olan sonuçta aday havuzu (`kurallar/hakem.havuz`) README girişleriyle tek model
çağrısında koşullara göre yargılanır; kurallar `kurallar/hakem.py`, hüküm `kurallar/hukum.py`.
Bağdaştırıcı `LONCA_HAKEM=codex|claude` (yalnız o); verilmezse arayanın tersi (`aile.sirali`:
web'i cevaplayan aile, web yoksa öneriyi veren aile); iki aile de aradıysa ya da ters aile
düşerse (ör. sınır dolu) kalan aile yargılar, notta "arayan ve yargılayan aynı aile". Hakeme
adayı kimin, hangi kaynağın bulduğu gitmez (`kurallar/hakem.aday_verisi`). Havuz web adaylarını
da içerir (`WEB_HAVUZ`). Claude yolu tek kurulumdan (`model_cagri.claude_sor`: bileşim
koruyucusu) `claude -p` ARAÇSIZ (göz kipi), ayar kaynağı ve oturum kalıcılığı kapalı, boş geçici
dizinde, model `LONCA_HAKEM_MODEL` (varsayılan sonnet), süre kutusu `SURE` sn. Cevap model
önbelleğinde (istem, bağdaştırıcı ve model karması). Hakem düşerse sıra değişmez, hüküm yok ve
nedeni yazılır; sonucun tamlığı ve çıkış kodu etkilenmez."""

import functools
import os
from collections.abc import Callable, Iterable
from typing import Any

from omurga.kesif import aile, butce, web_dogrula
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model_cagri as mc
from omurga.kesif import zengin as zg
from omurga.kesif.kurallar import amac as kam
from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar import hukum, kanit
from omurga.kesif.kurallar.temel import depo_mu, readme_girisi

SURUM, SURE, IKINCI_SURE = "2", 90, 120
ACIK = {"unknown", kanit.SUPHELI}  # ikinci bakışta sorulacak durumlar
PARCA = 12  # tek çağrıda aday: havuz bölünür, parçalar aynı anda (46 aday tek çağrıda 58 sn)
BAGDASTIRICI, MODEL = "LONCA_HAKEM", "LONCA_HAKEM_MODEL"
Sorucu = Callable[[str], dict]
TERS = aile.TERS
ARAYAN = "codex"  # öneri adımının ilk ailesi (aile bilinmezse arayan sayılır)
IKINCI_ADAY, IKINCI_PARCA = 10, 5  # ikinci bakışta en çok aday; tek çağrıda aday
IKINCI_ETIKET = ("uygun", "is_kanitli", "kismen", "bilinmiyor")  # elenen ve uzak düşen sorulmaz
WEB_HAVUZ = 12  # web sırasının ilk bu kadarı havuzda (kaynaşmış listede gerilerde kalsa da)


def bagdastirici(arayan: Iterable[str] = ()) -> tuple[tuple[str, ...], str]:
    """(sıralı aileler, Claude modeli): açıkça verilen `LONCA_HAKEM` (codex | claude) yalnız o;
    yoksa `aile.sirali("hakem", arayan)`: arayanın tersi önce (I-407), sonra kalan aile. Arayan
    verilmezse `ARAYAN`. Claude modeli `LONCA_HAKEM_MODEL` (varsayılan sonnet)."""
    secim = os.environ.get(BAGDASTIRICI)
    aileler = (secim,) if secim in TERS else aile.sirali("hakem", set(arayan) or {ARAYAN})
    return aileler, os.environ.get(MODEL) or "sonnet"


def arayanlar(sonuc: dict[str, Any]) -> set[str]:
    """Arayan aileler: web'i cevaplayan(lar), web yoksa öneriyi veren aile (bilinmezse `ARAYAN`)."""
    if web := (sonuc.get("web") or {}).get("aile"):
        return set(web.split("+"))
    oneri = (sonuc.get("modeller") or {}).get("oneri")
    return {oneri if oneri in TERS else ARAYAN}


def _model(aile_: str, model: str) -> str:
    return model if aile_ == "claude" else "-"


def _yargic(istemler: list[str], arayan: set[str], sor: Sorucu | None) -> tuple[mc.Cevap, str, str]:
    """Hakemin cevabı (parçalar aynı anda, her biri `model_cagri.ailece`; verilen `sor` yalnız ilk
    aile), modeli ve notu. Düşen parçanın adayları yargılanmamış kalır (`hukum.kapsam` görür);
    hepsi düşerse `ModelYok`."""
    aileler, model = bagdastirici(arayan)

    def parca(istem: str) -> mc.Cevap:
        return mc.ailece(
            aileler[:1] if sor else aileler,
            lambda a: _soru(istem, a, _model(a, model)),
            lambda a: sor or sorucu(a, _model(a, model)),
        )

    cevaplar, dusen = [], []
    for gelecek in kk.eszamanli([functools.partial(parca, i) for i in istemler]):
        try:
            cevaplar.append(gelecek.result())
        except mc.ModelYok as yok:
            dusen.append(str(yok))
    if not cevaplar:
        raise mc.ModelYok("; ".join(dict.fromkeys(dusen)))
    aile_ = cevaplar[0].aile
    ayni = arayan & {c.aile for c in cevaplar}
    not_ = f"arayan ve yargılayan aynı aile ({', '.join(sorted(ayni))})" if ayni else ""
    dusen += [n for c in cevaplar for n in c.dusen]
    veri = {"items": [oge for c in cevaplar for oge in c.veri["items"]]}
    return mc.Cevap(veri, "", aile_, list(dict.fromkeys(dusen))), _model(aile_, model), not_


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
    istemler = [kh.istem(sonuc["amac"], kosul, havuz[b : b + PARCA], sonuc["aranan"])
                for b in range(0, len(havuz), PARCA)]  # fmt: skip
    try:
        yargic, model, not_ = _yargic(istemler, arayanlar(sonuc), sor)
    except mc.ModelYok as yok:
        aile.kaydet(sonuc, "hakem", "-", [str(yok)])
        sonuc["hakem"] = {"hukum": None, "neden": f"hakem kullanılamadı: {yok}"}
        return
    aile.kaydet(sonuc, "hakem", yargic.aile, yargic.dusen)
    veri, aile_ = yargic.veri, yargic.aile
    cevap = hukum.Cevap(veri, okunamadi, ad_okunamadi, ad_denenen)
    yargi = hukum.yargila(havuz, kosul, veri)
    bozuk = hukum.kapsam(sonuc, len(yargi[0]), len(havuz), cevap)
    notlar = [not_] if not_ else []
    if derin:
        ikinci = sor or sorucu(aile_, model, IKINCI_SURE)
        yargi, notu = ikinci_bakis(sonuc, kosul, yargi, (f"{aile_}\n{model}", ikinci))
        notlar.append(notu)
    sonuc["hakem"] = hukum.sonucla(sonuc, (havuz, kosul), yargi, bozuk)
    sonuc["hakem"] |= {"bagdastirici": f"{aile_}/{model}", "butce_disi": butce.atlanan_sayisi(),
                       "notlar": notlar}  # fmt: skip


def _soru(istem: str, aile: str, model: str) -> mc.Soru:
    return mc.Soru(f"hakem{SURUM}\n{aile}\n{model}\n{istem}", istem, "kesif_hakem")


def ikinci_bakis(
    sonuc: dict[str, Any], kosul: list[kam.Kosul], yargi: hukum.Yargi, sorucu_: tuple[str, Sorucu]
) -> tuple[hukum.Yargi, str]:
    """İkinci bakış (yalnız `--derin`, I-406): listede önde gelen (`IKINCI_ADAY`; hakemden önceki
    sıra) ve işi ya da "girdi" koşulu bilinmeyen adaylar tam README'yle (`kh.odakli_readme`, en çok
    `kh.TAM_README` harf) yeniden sorulur: README'si kısa başlayan tanınmış araç geride kalmasın,
    README'nin sonundaki ihlal görülsün. `IKINCI_PARCA`'lık çağrılar aynı anda (süre kutusu
    `IKINCI_SURE`), ad karmasıyla karışık; aynı alıntı kuralı, kanıtlı durum ezilmez. Düşen
    parçanın adayları ilk yargıda kalır; (yargı, not)."""
    etiketler, durumlar = yargi
    sorulacak = [1, *kh.girdi_zorunlu(kosul), *kh.girdi_haric(kosul)]  # 1: işin kendisi
    secilen = [a for a in sonuc["adaylar"] if etiketler.get(a["ad"], ("",))[0] in IKINCI_ETIKET
               and ACIK & {durumlar[a["ad"]][i] for i in sorulacak}][:IKINCI_ADAY]  # fmt: skip
    sorulan = sorted({i for a in secilen for i in sorulacak if durumlar[a["ad"]][i] in ACIK})
    if not sorulan:
        return yargi, "ikinci bakış: doğrulanacak aday yok"
    alt = [kosul[i - 1] for i in sorulan]
    terim = {s for k in alt for s in k["metin"].casefold().split() if len(s) > 3}
    tam = [a | {"readme_hakem": readme_girisi(kh.odakli_readme(_tam_readme(a), terim),
                                              kh.TAM_README),
                "readme_azami": kh.TAM_README} for a in secilen]  # fmt: skip
    ogeler, dusen = _ikinci_sor(sonuc, alt, kh.havuz(tam), sorucu_)
    kanitlanan = 0
    for a, oge in ogeler:
        for j, s in kh.dogrulanan(a, alt, oge["checks"]).items():
            if s not in ACIK and durumlar[a["ad"]][sorulan[j - 1]] in ACIK:
                durumlar[a["ad"]][sorulan[j - 1]], kanitlanan = s, kanitlanan + 1
        etiketler[a["ad"]] = kh.etiket(kosul, durumlar[a["ad"]])
        asil = next(x for x in secilen if x["ad"] == a["ad"])  # tablo notu ilk bakışta kalmasın
        asil["hakem"] = f"{etiketler[a['ad']][0]}: {' '.join(oge['why'].split())[:100]}"
        asil["tam_readme"] = True
    if not ogeler and dusen:
        return yargi, f"ikinci bakış düştü ({dusen[0]}); ilk hüküm geçerli"
    not_ = f"ikinci bakış: {len(tam)} aday, {kanitlanan} koşul kanıtlandı"
    return (etiketler, durumlar), not_ + (f"; düşen parça {len(dusen)}" if dusen else "")


def _ikinci_sor(
    sonuc: dict[str, Any], alt: list[kam.Kosul], havuz: list[tuple[int, Any]],
    sorucu_: tuple[str, Sorucu],
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[str]]:  # fmt: skip
    """İkinci bakışın parçaları aynı anda: (aday, hakem öğesi) çiftleri ve düşen parça nedenleri."""
    parcalar = [havuz[b : b + IKINCI_PARCA] for b in range(0, len(havuz), IKINCI_PARCA)]
    isler = [
        functools.partial(
            mc.onbellekli,
            _soru(kh.istem(sonuc["amac"], alt, p, sonuc["aranan"]), *sorucu_[0].split("\n")),
            sorucu_[1],
        )
        for p in parcalar
    ]
    ogeler, dusen = [], []
    for p, gelecek in zip(parcalar, kk.eszamanli(isler), strict=True):
        try:
            veri, _ = gelecek.result()
        except mc.ModelYok as yok:
            dusen.append(str(yok))
            continue
        kimlik = dict(p)
        ogeler += [(kimlik[o["id"]], o) for o in veri["items"] if o["id"] in kimlik]
    return ogeler, dusen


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


def sorucu(aile_: str, model: str, sure: float | None = None) -> Sorucu:
    """Bağdaştırıcının tek soru işlevi (şema `kesif_hakem`; `model_cagri.sorucu`); süre kutusu
    `sure`, verilmezse `SURE` (ikinci bakış `IKINCI_SURE`)."""
    return mc.sorucu(aile_, "kesif_hakem", sure or SURE, model)
