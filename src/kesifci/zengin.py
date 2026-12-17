"""once-var-mi'nin aday zenginleştirmesi (ağ; `src/kesifci/once_var_mi.py` çağırır): GitHub repo
uç noktasından ölçüler, taşınan depo, README girişi, ecosyste.ms (paket: son sürüm, indirme,
bağımlı; awesome: kaç liste bölümünde), deps.dev Scorecard. Okumalar `kaynaklari`'nın koşu içi
tekil okumasından (`gh_oku`, `https_oku`) ve eşzamanlı havuzundan geçer; hata aday başına not olur,
değer uydurulmaz. Saf eşleme `src/kesifci/kurallar/`."""

import functools
import urllib.parse
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from kesifci import hak, onbellek, toplu
from kesifci import kaynaklari as kk
from kesifci._dis import Taranamadi, json_oku
from kesifci.kurallar import siralama, temel

TAZELENEN = 40  # ilk adaylar: canlı ad ve ölçü (tek GraphQL isteği)
TAZE_ALANLAR = ("ad", "link", "yildiz", "son_itme", "lisans", "acik_kayit", "sahip", "arsiv",
                "aciklama", "dogum", "ana_sayfa")  # fmt: skip
ZENGIN_AZAMI, SCORECARD_AZAMI, README_AZAMI, EKOSISTEM_AZAMI = 15, 5, 10, 20
EKOSISTEM = {
    "Python": "pypi",
    "JavaScript": "npm",
    "TypeScript": "npm",
    "Rust": "cargo",
    "Go": "go",
}
ECO = "https://packages.ecosyste.ms/api/v1/packages/lookup?"
ECO_SIRA = (
    "per_page=1&sort=downloads&order=desc"  # yalnız en çok indirilen (tam liste 80 MB olabilir)
)
AWESOME = "https://awesome.ecosyste.ms/api/v1/projects/lookup?"


def zenginlestir(adaylar: dict[str, temel.Aday], taranamadi: dict[str, str]) -> list[str]:
    """Listeden, HN'den ya da paketten gelen GitHub reposunun ölçülerini repo uç noktasından.
    GitHub'da bulunamayan depo (HTTP durumu 404; hata metni değil), hangi kaynaktan gelirse gelsin
    adaylardan çıkar ve döner (`sahip/ad`, küçük harf; not `repos/sahip/ad` kalır)."""
    yok = []
    eksik = [(k, a) for k, a in adaylar.items() if a["yildiz"] == "?" and temel.depo_mu(a["ad"])]
    eksik = eksik[:ZENGIN_AZAMI]
    toplu.onoku([a["ad"] for _, a in eksik])  # açıksa GraphQL'le tek istekte (çekirdek hak yemez)
    okuma = [functools.partial(kk.gh_oku, f"repos/{a['ad']}") for _, a in eksik]
    for (anahtar, a), cevap in zip(eksik, kk.eszamanli(okuma), strict=True):
        try:
            dolu = temel.aday_repodan(json_oku(cevap.result()))
            a.update({k: v for k, v in dolu.items() if k not in ("kaynak", "scorecard", "metin")})
            a["aciklama"] = dolu["aciklama"] if dolu["aciklama"] != "?" else a.get("aciklama", "?")
            a["metin"] = f"{dolu['metin']} {a.get('metin') or ''}"
        except kk.HATA as hata:
            taranamadi[f"repos/{a['ad']}"] = kk.neden(hata)
            if bulunamadi(hata):
                yok.append(a["ad"].lower())
                del adaylar[anahtar]
    return yok


def _canli(ad: str) -> temel.Aday | None:
    """Deponun koşu belleğindeki canlı satırı (ağa çıkmaz); yoksa None."""
    if (metin := onbellek.bak(toplu.anahtar(f"repos/{ad}", None, False))) is None:
        return None
    try:
        return temel.aday_repodan(json_oku(metin))
    except kk.HATA:
        return None


def tazele(sonuc: dict[str, Any], ek_adlar: Sequence[str] = ()) -> None:
    """İlk `TAZELENEN` adayın, web adaylarının ve `ek_adlar`ın (hakem havuzu) bugünkü adı ve ölçüsü
    tek toplu GraphQL okumasından (açıksa; tek tek REST'e düşmez): taşınan depo önceki satırıyla
    birleşir (aynı depo iki yer harcamaz), katalogdan gelen bayat ölçü ve arşiv işareti yenilenir.
    Okunamayan aday olduğu gibi kalır."""
    web = (sonuc.get("web") or {}).get("adaylar", [])
    adlar = [a["ad"] for a in [*sonuc["adaylar"][:TAZELENEN], *web]] + list(ek_adlar)
    adlar = [ad for ad in adlar if temel.depo_mu(ad)]
    toplu.onoku(adlar)
    istenen, satirlar = {ad.lower() for ad in adlar}, {}
    for a in sonuc["adaylar"]:
        if a["ad"].lower() in istenen and (canli := _canli(a["ad"])):
            a.update({k: canli[k] for k in TAZE_ALANLAR if canli[k] != "?"})
            a.pop("katalog_bayat", None)
        ilk = satirlar.setdefault(a["ad"].lower(), a)
        if ilk is not a:
            ilk["kaynak"] = list(dict.fromkeys([*ilk["kaynak"], *a["kaynak"]]))
    sonuc["adaylar"] = list(satirlar.values())
    for w in web:
        w["ad"] = canli["ad"] if (canli := _canli(w["ad"])) else w["ad"]
    for tasiyan, alan in ((sonuc.get("ad_tahmini"), "bulunan"), (sonuc, "dizin_komsu"),
                          (sonuc, "kanal_havuz")):  # fmt: skip
        if tasiyan and tasiyan.get(alan):
            tasiyan[alan] = [(_canli(ad) or {"ad": ad})["ad"] for ad in tasiyan[alan]]


def bulunamadi(hata: BaseException) -> bool:
    """Hata sunucunun HTTP 404 cevabı mı (yapılandırılmış durum; iletideki metne bakılmaz)."""
    return isinstance(hata, Taranamadi) and hata.http.durum == 404


def tasinanlar(adaylar: Sequence[temel.Aday]) -> list[tuple[temel.Aday, str]]:
    """Katalogdan (bayat) gelen adayların depo adı taşındıysa (GitHub eski adı yeni depoya
    yönlendirir) (aday, yeni `sahip/ad`); okunamayan aday atlanır (yalnız kayıt eşleşmesi için)."""
    adaylar = [a for a in adaylar if temel.depo_mu(a["ad"])]
    toplu.onoku([a["ad"] for a in adaylar])
    cevaplar = kk.eszamanli([functools.partial(kk.gh_oku, f"repos/{a['ad']}") for a in adaylar])
    tasinan = []
    for a, cevap in zip(adaylar, cevaplar, strict=True):
        try:
            yeni = str(json_oku(cevap.result())["full_name"])
        except kk.HATA:
            continue
        if yeni.lower() != a["ad"].lower() and temel.depo_mu(yeni):
            tasinan.append((a, yeni))
    return tasinan


def readme_oku(
    adaylar: dict[str, temel.Aday], kumeler: Sequence[set[str]], taranamadi: dict[str, str]
) -> None:
    """README'de eşleşip adında, açıklamasında, konusunda terimin hepsi geçmeyen adayların (en
    yıldızlı `README_AZAMI`) README girişini `readme_giris`'e yazar: kendini README'de anlatan
    araç (ilgi). Güvenilmeyen metindir: yalnız ilgi hesabında kullanılır, çıktıya girmez. Çekirdek
    hak azken (`hak.kisik`) okunmaz."""
    if hak.kisik():
        return
    eksik = [
        a
        for a in adaylar.values()
        if a.get("readme") and temel.depo_mu(a["ad"]) and siralama.ilgi(a, kumeler) < 1
    ]
    eksik.sort(key=lambda a: -a["yildiz"] if isinstance(a["yildiz"], int) else 0)
    eksik = eksik[:README_AZAMI]
    toplu.readme_onoku([a["ad"] for a in eksik])  # açıksa GraphQL'le toplu (çekirdek hak yemez)
    oku = [functools.partial(kk.gh_oku, f"repos/{a['ad']}/readme", ham=True) for a in eksik]
    for a, cevap in zip(eksik, kk.eszamanli(oku), strict=True):
        try:
            a["readme_giris"] = temel.readme_girisi(cevap.result())
        except kk.HATA as hata:
            taranamadi[f"repos/{a['ad']}/readme"] = kk.neden(hata)[:120]


def _eco(adres: str, tur: type = dict) -> Any:  # JSON gövdesi
    """ecosyste.ms okuması; 404 (kayıt yok) None'dır, başka hata `Taranamadi`."""
    try:
        return json_oku(kk.https_oku(adres), tur=tur)
    except Taranamadi as hata:
        if bulunamadi(hata):
            return None
        raise


def ekosistem(adaylar: Iterable[temel.Aday], taranamadi: dict[str, str]) -> None:
    """İlk `EKOSISTEM_AZAMI` GitHub adayına ecosyste.ms: dilinin en çok indirilen paketinden son
    sürüm, indirme, bağımlı; awesome listelerinde kaç bölümde (`awesome` yerel dizinden dolduysa
    sorulmaz: `kaynak_yuva.liste_izi`). Hata aday başına not olur, öteki
    adayların gelmiş verisi atılmaz (istekler zaten eşzamanlı gitti); sonuçlar sırayla işlenir."""
    secilen = [a for a in adaylar if isinstance(a["yildiz"], int)][:EKOSISTEM_AZAMI]
    isler: list[Callable[[], Any]] = []
    for a in secilen:
        depo = urllib.parse.urlencode({"repository_url": f"https://github.com/{a['ad']}"})
        eko = EKOSISTEM.get(a.get("dil") or "")
        paket = f"{ECO}{depo}&ecosystem={eko}&{ECO_SIRA}"
        isler += [
            functools.partial(_eco, paket, list) if eko else lambda: None,
            functools.partial(_eco, AWESOME + urllib.parse.urlencode({"url": a["link"]}))
            if "awesome" not in a
            else lambda: None,
        ]
    cevaplar = kk.eszamanli(isler)
    for a, paket_cevabi, awesome in zip(secilen, cevaplar[::2], cevaplar[1::2], strict=True):
        try:
            if eko := EKOSISTEM.get(a.get("dil") or ""):
                ozet = temel.paket_ozeti(paket_cevabi.result() or [])
                a.update(ozet | ({"eko": eko} if ozet else {}))
            if (proje := awesome.result()) is not None:
                a["awesome"] = len(set(proje.get("categories") or []))
        except kk.HATA as hata:
            taranamadi[f"ecosyste.ms/{a['ad']}"] = kk.neden(hata)[:120]


def scorecard(repo: str) -> str:
    """deps.dev proje kaydındaki OpenSSF Scorecard puanı; kayıt yoksa "yok"."""
    try:
        proje = urllib.parse.quote(f"github.com/{repo}", safe="")
        veri = json_oku(kk.https_oku(f"https://api.deps.dev/v3/projects/{proje}"))
    except Taranamadi as hata:
        if bulunamadi(hata):
            return "yok"
        raise
    puan = (veri.get("scorecard") or {}).get("overallScore")
    return "yok" if puan is None else str(puan)


def puanla(adaylar: Iterable[temel.Aday], bakilan: list[str], taranamadi: dict[str, str]) -> None:
    """Sıradaki ilk GitHub adaylarına deps.dev Scorecard puanı (eşzamanlı). Hata aday başına not
    ("deps.dev/sahip/ad"); en az bir puan geldiyse deps.dev bakıldı, hiçbiri gelmediyse kaynak
    taranamadı."""
    repolar = [a for a in adaylar if isinstance(a["yildiz"], int)][:SCORECARD_AZAMI]
    if not repolar:
        return  # bakılacak aday yok: deps.dev "bakıldı" sayılmaz
    puanlar = kk.eszamanli([functools.partial(scorecard, a["ad"]) for a in repolar])
    hatalar = {}
    for a, puan in zip(repolar, puanlar, strict=True):
        try:
            a["scorecard"] = puan.result()
        except kk.HATA as hata:
            hatalar[f"deps.dev/{a['ad']}"] = kk.neden(hata)
    if len(hatalar) == len(repolar):
        taranamadi["deps.dev"] = next(iter(hatalar.values()))
    else:
        bakilan.append("deps.dev")
        taranamadi |= hatalar
