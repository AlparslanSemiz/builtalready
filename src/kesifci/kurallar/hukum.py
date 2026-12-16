"""Keşifçi hakeminin genel hükmü (saf; tur 10 T4): hakem cevabı kanıta çevrilir (`hakem`),
adaylar yeniden sıralanır, hüküm koddan çıkar (modelin beyanından değil):
- `kullan`: en az bir adayın işi (`is`) birebir alıntıyla kanıtlı ve hiçbir "girdi" koşulunu
  çiğnemiyor; kanıtı bulunmayan öteki koşul bunu engellemez, hükümde ayrı yazılır (`ayrinti`);
- `catalla-ya-da-parca`: işi kanıtlı aday yok, bir zorunluyu kanıtla karşılayan (elenmemiş) var;
- `hicbiri`: yalnız kapsam tam (hiçbir kaynak eksik değil, model yolu kullanıldı, havuzun hepsi
  yargılandı, README'ler okundu) VE modelin kendi ad tahminleri de doğrulanıp hakemden uygun
  değil aldı VE hiçbir aday bütün zorunlularda kanıtlı değil VE her yargılanan aday bir koşulu
  kanıtla çiğniyor (kanıtsız "unknown" tek başına "hiçbiri"ye götürmez);
- `belirsiz`: öteki her durum (nedenleriyle). Eksik sonuç asla "hiçbiri" olmaz."""

from typing import Any, NamedTuple

from omurga.kesif.kurallar import hakem as kh
from omurga.kesif.kurallar.amac import Kosul
from omurga.kesif.kurallar.olcum import eksik_kaynaklar
from omurga.kesif.kurallar.temel import Aday, hucre

Etiketler = dict[str, tuple[str, int]]  # ad → (etiket, karşılanan zorunlu)


class Cevap(NamedTuple):
    """Şemaya uymuş hakem cevabı ve bağdaştırıcının okuyamadığı README sayısı (kapsam)."""

    veri: dict[str, Any]
    readme_okunamadi: int = 0


def yargila(
    havuz: list[tuple[int, Aday]], kosul: list[Kosul], veri: dict
) -> tuple[Etiketler, dict[str, dict[int, str]]]:
    """Şemaya uymuş hakem cevabından kanıtlı etiketler ve koşul durumları; verilmeyen ya da
    tekrar eden kimlik yok sayılır (hakem aday uyduramaz). Adaya tablo notu (`hakem`) yazılır."""
    kimlik, etiketler, durumlar = dict(havuz), {}, {}
    for oge in veri["items"]:
        a = kimlik.get(oge["id"])
        if a is None or a["ad"] in etiketler:
            continue
        durumlar[a["ad"]] = kh.dogrulanan(a, kosul, oge["checks"])
        etiketler[a["ad"]] = kh.etiket(kosul, durumlar[a["ad"]])
        a["hakem"] = f"{etiketler[a['ad']][0]}: {' '.join(oge['why'].split())[:100]}"
    return etiketler, durumlar


def ayrinti(ad: str, kosul: list[Kosul], durum: dict[int, str]) -> dict[str, Any]:
    """Önde gelen adayın koşulları ayrı ayrı: kanıtlı, bilinmiyor, çiğnenen (metinleriyle)."""
    grup = {"met": "kanitli", "unknown": "bilinmiyor", "violated": "cignenen"}
    sonuc: dict[str, Any] = {"aday": ad, "kanitli": [], "bilinmiyor": [], "cignenen": []}
    for i, s in durum.items():
        sonuc[grup[s]].append(kosul[i - 1]["metin"])
    return sonuc


def eksikler(sonuc: dict[str, Any], yargilanan: int, havuz_boyu: int, readme: int) -> list[str]:
    """Kapsam boşlukları: taranamayan kaynak, kullanılamayan model yolu, hakemin atladığı aday,
    okunamayan README."""
    eksik = list(eksik_kaynaklar(sonuc))
    eksik += [] if "model" in sonuc["bakilan_kaynaklar"] else ["model yolu"]
    eksik += [f"hakem {yargilanan}/{havuz_boyu}"] if yargilanan < havuz_boyu else []
    return eksik + ([f"README okunamadı: {readme}"] if readme else [])


def ad_bosluklari(ad_tahmini: dict[str, Any], etiketler: Etiketler) -> list[str]:
    """Modelin ad tahminlerinden doğrulanamayan (katalogda yok) ve hakemin yargılamadığı."""
    verilen, bulunan = ad_tahmini.get("verilen", []), ad_tahmini.get("bulunan", [])
    bosluk = [f"ad tahmini doğrulanamadı: {len(verilen) - len(bulunan)}/{len(verilen)}"]
    bosluk = bosluk if len(bulunan) < len(verilen) else []
    yargisiz = [a for a in bulunan if a not in etiketler]
    return bosluk + ([f"ad tahmini yargılanmadı: {len(yargisiz)}"] if yargisiz else [])


def hukum(etiketler: Etiketler, eksik: list[str]) -> str:
    """Genel hüküm (modül belgesi); `eksik` kapsam ve ad tahmini boşlukları."""
    if any(e in kh.KULLANILIR for e, _ in etiketler.values()):
        return "kullan"
    if any(e in ("kismen", "varsayim_ihlal") and n for e, n in etiketler.values()):
        return "catalla-ya-da-parca"
    return "belirsiz" if eksik or kanitsiz(etiketler) else "hicbiri"


def kanitsiz(etiketler: Etiketler) -> list[str]:
    """Hiçbir koşulda kanıt verilmemiş aday sayısı (boşsa yok): böyle aday "hiçbiri"yi engeller."""
    n = sum(e == "bilinmiyor" for e, _ in etiketler.values())
    return [f"kanıtsız aday: {n}"] if n else []


def uygula(
    sonuc: dict[str, Any], havuz: list[tuple[int, Aday]], kosul: list[Kosul], cevap: Cevap
) -> dict[str, Any]:
    """Hakem cevabını uygular: etiketler, yeniden sıra (`hakem.sirala`), hüküm ve kapsam özeti."""
    etiketler, durumlar = yargila(havuz, kosul, cevap.veri)
    duz = {ad: e for ad, (e, _) in etiketler.items()}
    sonuc["adaylar"] = kh.sirala(sonuc["adaylar"], duz, {a["ad"] for _, a in havuz})
    onde = next((a["ad"] for a in sonuc["adaylar"] if a["ad"] in durumlar), None)
    eksik = eksikler(sonuc, len(etiketler), len(havuz), cevap.readme_okunamadi)
    eksik += ad_bosluklari(sonuc.get("ad_tahmini") or {}, etiketler)
    karar = hukum(etiketler, eksik)
    eksik += kanitsiz(etiketler) if karar == "belirsiz" else []
    sayilar = {e: n for e in kh.SIRA if e and (n := list(duz.values()).count(e))}
    kapsam = {"kaynak": len(sonuc["bakilan_kaynaklar"]), "aday": len(sonuc["adaylar"]),
              "havuz": len(havuz), "yargilanan": len(etiketler), "kosul": len(kosul)}  # fmt: skip
    neden = eksik if karar == "belirsiz" else []
    ozet = {"hukum": karar, "neden": neden, "eksik": eksik, "sayilar": sayilar, "kapsam": kapsam}
    return ozet | ({"ayrinti": ayrinti(onde, kosul, durumlar[onde])} if onde else {})


def ozet_satiri(h: dict[str, Any]) -> str:
    """Tablonun üstündeki hüküm satırı ve kapsam (tek satır)."""
    if not h.get("hukum"):
        return f"Hüküm: yok ({hucre(h.get('neden') or 'hakem çalışmadı')})"
    say, k = h["sayilar"], h["kapsam"]
    bas = {
        "kullan": f"KULLAN ({say.get('uygun', 0) + say.get('is_kanitli', 0)} adayın işi kanıtlı)",
        "catalla-ya-da-parca": "ÇATALLA YA DA PARÇASINI AL (tam uyan yok, kısmen uyan var)",
        "hicbiri": "HİÇBİRİ (kapsam tam; ad tahminleri de uymadı)",
        "belirsiz": f"BELİRSİZ ({'; '.join(h['neden'])})",
    }[h["hukum"]]
    kapsam = (f"kapsam: {k['kaynak']} kaynak, {k['aday']} aday, hakeme {k['havuz']}, yargılanan "
              f"{k['yargilanan']}, koşul {k['kosul']}; elenen {say.get('elendi', 0)}")  # fmt: skip
    return hucre(f"Hüküm: {bas} · {kapsam}{_ayrinti_metni(h.get('ayrinti'))}")


def _ayrinti_metni(ay: dict[str, Any] | None) -> str:
    if not ay:
        return ""
    adlar = (("kanitli", "kanıtlı"), ("bilinmiyor", "bilinmiyor"), ("cignenen", "çiğnenen"))
    parca = [f"{ad}: {', '.join(ay[k]) or '-'}" for k, ad in adlar]
    return f" · önde {ay['aday']}: " + "; ".join(parca)
