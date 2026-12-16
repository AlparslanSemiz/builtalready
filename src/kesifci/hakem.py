"""Keşifçi hakemi (deneysel; `KESIF_HAKEMLI=1`, seçim `amac.acik`, amaç belirtimiyle birlikte): amaç
belirtimi olan sonuçta aday havuzu (`kurallar/hakem.havuz`) README girişleriyle tek model
çağrısında koşullara göre yargılanır; kurallar `kurallar/hakem.py`, hüküm `kurallar/hukum.py`.
Bağdaştırıcı `KESIF_HAKEM=codex|claude` (yalnız o); verilmezse arayanın tersi (`aile.sirali`:
web'i cevaplayan aile, web yoksa öneriyi veren aile); iki aile de aradıysa ya da ters aile
düşerse (ör. sınır dolu) kalan aile yargılar, notta "arayan ve yargılayan aynı aile". Hakeme
adayı kimin, hangi kaynağın bulduğu gitmez (`kurallar/hakem.aday_verisi`). Havuz web adaylarını
da içerir (`WEB_HAVUZ`). Claude yolu tek kurulumdan (`model_cagri.claude_sor`: bileşim
koruyucusu) `claude -p` ARAÇSIZ (göz kipi), ayar kaynağı ve oturum kalıcılığı kapalı, boş geçici
dizinde, model `KESIF_HAKEM_MODEL` (varsayılan sonnet), süre kutusu `SURE` sn. Cevap model
önbelleğinde (istem, bağdaştırıcı ve model karması). Hakem düşerse sıra değişmez, hüküm yok ve
nedeni yazılır; sonucun tamlığı ve çıkış kodu etkilenmez."""

import functools
import os
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from kesifci import aile, butce, ek_kanit, web_dogrula
from kesifci import kaynaklari as kk
from kesifci import model_cagri as mc
from kesifci import zengin as zg
from kesifci.kurallar import amac as kam
from kesifci.kurallar import hakem as kh
from kesifci.kurallar import hukum, kanit
from kesifci.kurallar.temel import depo_mu, readme_girisi

SURUM, SURE, IKINCI_SURE = "2", 90, 120
ACIK = {"unknown", kanit.SUPHELI}  # ikinci bakışta sorulacak durumlar
PARCA = 12  # tek çağrıda aday: havuz bölünür, parçalar aynı anda (46 aday tek çağrıda 58 sn)
BAGDASTIRICI, MODEL = "KESIF_HAKEM", "KESIF_HAKEM_MODEL"
Sorucu = Callable[[str], dict]
TERS = aile.TERS
ARAYAN = "codex"  # öneri adımının ilk ailesi (aile bilinmezse arayan sayılır)
IKINCI_ADAY, IKINCI_PARCA = 10, 5  # ikinci bakışta en çok aday; tek çağrıda aday
UYGUN_DENETIM = 3  # ilk bakışta "uygun" çıkan ilk bu kadar aday tam README'yle yeniden sınanır
IKINCI_ETIKET = ("uygun", "is_kanitli", "kismen", "bilinmiyor")  # elenen ve uzak düşen sorulmaz
WEB_HAVUZ = 12  # web sırasının ilk bu kadarı havuzda (kaynaşmış listede gerilerde kalsa da)


def bagdastirici(arayan: Iterable[str] = ()) -> tuple[tuple[str, ...], str]:
    """(sıralı aileler, Claude modeli): açıkça verilen `KESIF_HAKEM` (codex | claude) yalnız o;
    yoksa `aile.sirali("hakem", arayan)`: arayanın tersi önce (I-407), sonra kalan aile. Arayan
    verilmezse `ARAYAN`. Claude modeli `KESIF_HAKEM_MODEL` (varsayılan sonnet)."""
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


def _yargic(
    istemler: list[str], arayan: set[str], sor: Sorucu | None, sure: float | None = None
) -> tuple[mc.Cevap, str, str]:
    """Hakemin cevabı (parçalar aynı anda, her biri `model_cagri.ailece`; verilen `sor` yalnız ilk
    aile), modeli ve notu. Düşen parçanın adayları yargılanmamış kalır (`hukum.kapsam` görür);
    hepsi düşerse `ModelYok`."""
    aileler, model = bagdastirici(arayan)

    def parca(istem: str) -> mc.Cevap:
        return mc.ailece(
            aileler[:1] if sor else aileler,
            lambda a: _soru(istem, a, _model(a, model)),
            lambda a: sor or sorucu(a, _model(a, model), sure),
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
    okunamadi = readme_oku([a for _, a in havuz], derin)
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
        yargi, notu = ikinci_bakis(sonuc, kosul, yargi, sor)
        notlar.append(notu)
    sonuc["hakem"] = hukum.sonucla(sonuc, (havuz, kosul), yargi, bozuk)
    sonuc["hakem"] |= {"bagdastirici": f"{aile_}/{model}", "butce_disi": butce.atlanan_sayisi(),
                       "notlar": notlar}  # fmt: skip
    _risk(sonuc)


def _risk(sonuc: dict[str, Any]) -> None:
    """Öndeki adayın şart dışı riskleri hükmün yanına (`hukum.riskler`)."""
    if ay := sonuc["hakem"].get("ayrinti"):
        onde = next(a for a in sonuc["adaylar"] if a["ad"] == ay["aday"])
        ay["risk"] = hukum.riskler(onde, datetime.now(UTC).date())


def _soru(istem: str, aile: str, model: str) -> mc.Soru:
    return mc.Soru(f"hakem{SURUM}\n{aile}\n{model}\n{istem}", istem, "kesif_hakem")


def ikinci_bakis(
    sonuc: dict[str, Any], kosul: list[kam.Kosul], yargi: hukum.Yargi, sor: Sorucu | None = None
) -> tuple[hukum.Yargi, str]:
    """İkinci bakış (yalnız `--derin`, I-406): listede önde gelen (`IKINCI_ADAY`; hakemden önceki
    sıra), işi ya da "girdi" koşulu bilinmeyen adaylar ve ilk `UYGUN_DENETIM` "uygun" aday tam
    README'yle (`kh.odakli_readme`, en çok `kh.TAM_README` harf) yeniden sorulur: README'si kısa
    başlayan tanınmış araç geride kalmasın, README'nin sonundaki ihlal görülsün. `IKINCI_PARCA`'lık
    çağrılar aynı anda (`_yargic`: süre kutusu `IKINCI_SURE`, düşen aileden sonra öteki), ad
    karmasıyla karışık; aynı alıntı kuralı; durumların birleşmesi `_ikinci_durum`. Cevapsız aday ilk
    yargıda kalır; (yargı, not)."""
    etiketler, durumlar = yargi
    secilen, sorulan = _ikinci_secim(sonuc["adaylar"], kosul, yargi)
    if not sorulan:
        return yargi, "ikinci bakış: doğrulanacak aday yok"
    alt = [kosul[i - 1] for i in sorulan]
    terim = {s for k in alt for s in k["metin"].casefold().split() if len(s) > 3}
    tam = [a | {"readme_hakem": readme_girisi(kh.odakli_readme(_tam_readme(a), terim),
                                              kh.TAM_README),
                "readme_azami": kh.TAM_README} for a in secilen]  # fmt: skip
    havuz = kh.havuz(tam)
    istemler = [kh.istem(sonuc["amac"], alt, havuz[b : b + IKINCI_PARCA], sonuc["aranan"])
                for b in range(0, len(havuz), IKINCI_PARCA)]  # fmt: skip
    try:
        cevap, _, _ = _yargic(istemler, arayanlar(sonuc), sor, IKINCI_SURE)
    except mc.ModelYok as yok:
        return yargi, f"ikinci bakış düştü ({yok}); ilk hüküm geçerli"
    kimlik = dict(havuz)
    ogeler = [(kimlik[o["id"]], o) for o in cevap.veri["items"] if o["id"] in kimlik]
    kanitlanan = 0
    for a, oge in ogeler:
        for j, s in kh.dogrulanan(a, alt, oge["checks"]).items():
            yeni = _ikinci_durum(durumlar[a["ad"]][sorulan[j - 1]], s, sorulan[j - 1])
            kanitlanan += yeni == s != durumlar[a["ad"]][sorulan[j - 1]]
            durumlar[a["ad"]][sorulan[j - 1]] = yeni
        etiketler[a["ad"]] = kh.etiket(kosul, durumlar[a["ad"]])
        asil = next(x for x in secilen if x["ad"] == a["ad"])  # tablo notu ilk bakışta kalmasın
        asil["hakem"] = f"{etiketler[a['ad']][0]}: {' '.join(oge['why'].split())[:100]}"
        asil["tam_readme"] = True
    not_ = f"ikinci bakış: {len(tam)} aday, {kanitlanan} koşul kanıtlandı"
    eksik = len(tam) - len(ogeler)
    return (etiketler, durumlar), not_ + (f"; cevapsız {eksik}" if eksik else "")


def _ikinci_secim(
    adaylar: list[dict[str, Any]], kosul: list[kam.Kosul], yargi: hukum.Yargi
) -> tuple[list[dict[str, Any]], list[int]]:
    """(ikinci bakışa giren adaylar, sorulacak koşul numaraları): ilk `UYGUN_DENETIM` "uygun" aday
    bütün koşullarıyla (README'nin tamamı okunmadan "kullan" denmez), sonra önce gelenlerden açık
    koşulu olanlar; en çok `IKINCI_ADAY`."""
    etiketler, durumlar = yargi
    sorulacak = [1, *kh.girdi_zorunlu(kosul), *kh.girdi_haric(kosul)]  # 1: işin kendisi
    sirali = [a for a in adaylar if etiketler.get(a["ad"], ("",))[0] in IKINCI_ETIKET]
    uygun = [a for a in sirali if etiketler[a["ad"]][0] == "uygun"][:UYGUN_DENETIM]
    acik = {a["ad"]: {i for i in sorulacak if durumlar[a["ad"]][i] in ACIK} for a in sirali}
    acik |= {a["ad"]: set(sorulacak) for a in uygun}
    secilen = [*uygun, *(a for a in sirali if acik[a["ad"]] and a not in uygun)][:IKINCI_ADAY]
    return secilen, sorted(set().union(*(acik[a["ad"]] for a in secilen)))


def _ikinci_durum(ilk: str, yeni: str, kosul_no: int) -> str:
    """Koşulun ikinci bakıştan sonraki durumu: açık olan kanıtlananı alır; kanıtlı şartın (iş değil)
    README'nin devamında alıntıyla çiğnendiği görülürse `CELISKI` (kilitli L2: "kanunlar kapsam
    dışı" notu sondaydı, araç "kullan" aldı); başka kanıt ezilmez."""
    if ilk in ACIK:
        return ilk if yeni in ACIK else yeni
    return kanit.CELISKI if (ilk, yeni) == ("met", "violated") and kosul_no > 1 else ilk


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
        if w["ad"].lower() not in gorulen:  # eski adla tahmin: depo listede yeni adıyla var
            sonuc["adaylar"].append(w["aday"] | {"kaynak": ["model"]})
        bulunan.append(w["ad"])
    return bulunan, sayac["okunamadi"], len(disarida) - len(dogru)  # doğrulanan havuzda sayılır


def readme_oku(adaylar: list[dict[str, Any]], derin: bool = False) -> int:
    """Havuzdaki depoların README girişi (`readme_hakem`, en çok `kh.README_AZAMI` harf) ve
    README'nin kendi sınırlama cümleleri (`kh.sinirlamalar`); eşzamanlı, koşu içi tekil okuma.
    README'si kısa araca ek kanıt (`ek_kanit`; derin koşuda ana sayfa da).
    README'si olmayan (404) eksik sayılmaz; öteki hata sayısı döner (kapsam oranına girer,
    `kurallar/hukum.kapsam`)."""
    eksik = [a for a in adaylar if depo_mu(a["ad"]) and not a.get("readme_hakem")]
    oku = [functools.partial(kk.gh_oku, f"repos/{a['ad']}/readme", ham=True) for a in eksik]
    hata = 0
    for a, cevap in zip(eksik, kk.eszamanli(oku), strict=True):
        try:
            metin = cevap.result()
            giris, sinir = readme_girisi(metin, kh.README_AZAMI), kh.sinirlamalar(metin)
            a["readme_hakem"] = f"{giris} {sinir}" if sinir and sinir not in giris else giris
        except kk.HATA as h:
            hata += not zg.bulunamadi(h)
    ek_kanit.ekle(adaylar, sayfa=derin)
    return hata


def sorucu(aile_: str, model: str, sure: float | None = None) -> Sorucu:
    """Bağdaştırıcının tek soru işlevi (şema `kesif_hakem`; `model_cagri.sorucu`); süre kutusu
    `sure`, verilmezse `SURE` (ikinci bakış `IKINCI_SURE`)."""
    return mc.sorucu(aile_, "kesif_hakem", sure or SURE, model)
