"""Keşifçi hakeminin genel hükmü (saf; tur 10 T4, denetim 1-3): hakem cevabı kanıta çevrilir
(`hakem`), adaylar yeniden sıralanır, hüküm koddan çıkar (modelin beyanından değil):
- `kullan`: bir adayda iş VE bütün "girdi" zorunluları kanıtlı, "girdi" ihlali yok;
- `dogrula`: işi kanıtlı aday var ama "girdi" zorunlularından en az biri bilinmiyor (başlıkta aday
  ve doğrulanacak koşullar);
- `parca`: işi kanıtlı aday yok, bir zorunluyu kanıtla karşılayan (elenmemiş) var;
- `guclu-aday-yok`: yargılananların hiçbirinde iş kanıtlı değil ve kapsam sağlam (arama yokluğu
  kanıtlayamaz; dürüst karşılık budur); yargılanan, kanıtsız (`bilinmiyor` etiketli, en çok 5
  adıyla), elenen ve yargılanmayan sayısı yazılır;
- `belirsiz`: yalnız kapsam bozuksa (`kapsam`): arama kaynağı düştü (puanlama kaynakları sayılmaz),
  model yolu yok, hakem adayların bir kısmını atladı ya da okunamayan README ve ad tahmini oranı
  ≥ `OKUNAMADI_ORANI`. Tek okunamayan README ya da tek kanıtsız aday kapsamı bozmaz."""

from datetime import date
from typing import Any, NamedTuple

from kesifci.kurallar import hakem as kh
from kesifci.kurallar import kanit
from kesifci.kurallar.amac import Kosul
from kesifci.kurallar.olcum import eksik_kaynaklar
from kesifci.kurallar.siralama import kalite_notlari
from kesifci.kurallar.temel import Aday, hucre

Etiketler = dict[str, tuple[str, int]]  # ad → (etiket, karşılanan zorunlu)
Yargi = tuple[Etiketler, dict[str, dict[int, str]]]  # etiketler ve koşul durumları
Baglam = tuple[list[tuple[int, Aday]], list[Kosul]]  # havuz ve koşullar
OKUNAMADI_ORANI, KANITSIZ_AD = 0.2, 5
YENI = 30  # gün: bundan genç depo uyarıyla gösterilir
PUANLAMA = ("deps.dev", "ecosyste.ms")  # aday bulmaz, puanlar: düşmesi kapsamı bozmaz


class Cevap(NamedTuple):
    """Şemaya uymuş hakem cevabı, bağdaştırıcının okuyamadığı README ve ad tahmini sayısı,
    `repos/` ile denenip havuza girmeyen ad tahmini sayısı (havuzla birlikte kapsam paydası)."""

    veri: dict[str, Any]
    readme_okunamadi: int = 0
    ad_okunamadi: int = 0
    ad_denenen: int = 0


def yargila(havuz: list[tuple[int, Aday]], kosul: list[Kosul], veri: dict) -> Yargi:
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
    """Önde gelen adayın koşulları ayrı ayrı: kanıtlı, bilinmiyor, çiğnenen; doğrulanacaklar
    (bilinmeyen "girdi" zorunluları)."""
    grup = {
        "met": "kanitli",
        "unknown": "bilinmiyor",
        "violated": "cignenen",
        kanit.SUPHELI: "bilinmiyor",
        kanit.CELISKI: "bilinmiyor",
    }
    sonuc: dict[str, Any] = {"aday": ad, "kanitli": [], "bilinmiyor": [], "cignenen": []}
    for i, s in durum.items():
        sonuc[grup[s]].append(kosul[i - 1]["metin"])
    sonuc["dogrula"] = [kosul[i - 1]["metin"] for i in kh.girdi_zorunlu(kosul)
                        if durum[i] == "unknown"]  # fmt: skip
    sonuc["dogrula"] += [f"{kosul[i - 1]['metin']} (GitHub dili öyle diyor; istenmiyordu)"
                         for i in kh.girdi_haric(kosul) if durum[i] == kanit.SUPHELI]  # fmt: skip
    sonuc["dogrula"] += [f"{kosul[i - 1]['metin']} (README'nin devamı tersini söylüyor)"
                         for i, s in durum.items() if s == kanit.CELISKI]  # fmt: skip
    sonuc["haric_bilinmiyor"] = [kosul[i - 1]["metin"] for i in kh.girdi_haric(kosul)
                                 if durum[i] == "unknown"]  # fmt: skip
    return sonuc


def kapsam(sonuc: dict[str, Any], yargilanan: int, havuz_boyu: int, cevap: Cevap) -> list[str]:
    """Kapsamı bozan nedenler (boşsa sağlam; modül belgesi)."""
    bozuk = [k for k in eksik_kaynaklar(sonuc) if k.split(" (")[0] not in PUANLAMA]
    bozuk += [] if "model" in sonuc["bakilan_kaynaklar"] else ["model yolu"]
    bozuk += [f"hakem {yargilanan}/{havuz_boyu}"] if yargilanan < havuz_boyu else []
    okunamadi = cevap.readme_okunamadi + cevap.ad_okunamadi
    payda = max(1, havuz_boyu + cevap.ad_denenen)
    if okunamadi / payda >= OKUNAMADI_ORANI:
        bozuk.append(f"okunamadı: {okunamadi}/{payda} (README ya da ad tahmini)")
    return bozuk


def hukum(etiketler: Etiketler, bozuk: list[str]) -> str:
    """Genel hüküm (modül belgesi); `bozuk` kapsam nedenleri."""
    duz = [e for e, _ in etiketler.values()]
    if "uygun" in duz:
        return "kullan"
    if "is_kanitli" in duz:
        return "dogrula"
    if any(e in ("kismen", "varsayim_ihlal") and n for e, n in etiketler.values()):
        return "parca"
    return "belirsiz" if bozuk else "guclu-aday-yok"


def uygula(
    sonuc: dict[str, Any], havuz: list[tuple[int, Aday]], kosul: list[Kosul], cevap: Cevap
) -> dict[str, Any]:
    """Hakem cevabını uygular: etiketler, yeniden sıra, hüküm ve kapsam özeti."""
    yargi = yargila(havuz, kosul, cevap.veri)
    return sonucla(sonuc, (havuz, kosul), yargi, kapsam(sonuc, len(yargi[0]), len(havuz), cevap))


def sonucla(
    sonuc: dict[str, Any], baglam: Baglam, yargi: Yargi, bozuk: list[str]
) -> dict[str, Any]:
    """Etiketlerden sıra, hüküm, sayılar ve ayrıntı (ikinci bakış da buradan geçer)."""
    (havuz, kosul), (etiketler, durumlar) = baglam, yargi
    duz = {ad: e for ad, (e, _) in etiketler.items()}
    sonuc["adaylar"] = kh.sirala(sonuc["adaylar"], duz, {a["ad"] for _, a in havuz})
    karar = hukum(etiketler, bozuk)
    onde = next((a for a in sonuc["adaylar"] if a["ad"] in durumlar), None)
    kanitsiz = [ad for ad, e in duz.items() if e == "bilinmiyor"]
    kapsam_ = {"kaynak": len(sonuc["bakilan_kaynaklar"]), "aday": len(sonuc["adaylar"]),
               "havuz": len(havuz), "yargilanan": len(etiketler), "kosul": len(kosul),
               "kanitsiz": len(kanitsiz), "kanitsiz_ad": kanitsiz[:KANITSIZ_AD],
               "yargilanmayan": len(sonuc["adaylar"]) - len(etiketler)}  # fmt: skip
    ozet = {"hukum": karar, "neden": bozuk if karar == "belirsiz" else [], "eksik": bozuk,
            "sayilar": {e: n for e in kh.SIRA if e and (n := list(duz.values()).count(e))},
            "kapsam": kapsam_, "etiketler": duz}  # fmt: skip
    if onde is None:
        return ozet
    ay = ayrinti(onde["ad"], kosul, durumlar[onde["ad"]])
    return ozet | {"ayrinti": ay | {"tam_readme": bool(onde.get("tam_readme"))}}


def riskler(aday: Aday, bugun: date) -> list[str]:
    """Öndeki adayın şart dışı riskleri (eleme ya da sıra değil, uyarı): kalite notları ve `YENI`
    günden genç depo (denenmemiş)."""
    dogum = str(aday.get("dogum") or "?")
    yas = (bugun - date.fromisoformat(dogum)).days if dogum != "?" else YENI
    tam = {"lisans": "?", "yildiz": "?"} | aday
    return kalite_notlari(tam, bugun) + ([f"{yas} günlük depo"] if yas < YENI else [])


def ozet_satiri(h: dict[str, Any]) -> str:
    """Tablonun üstündeki hüküm satırı ve kapsam (tek satır)."""
    if not h.get("hukum"):
        return f"Hüküm: yok ({hucre(h.get('neden') or 'hakem çalışmadı')})"
    say, k, ay = h["sayilar"], h["kapsam"], h.get("ayrinti") or {}
    haric = ", ".join(ay.get("haric_bilinmiyor", []))
    bas = {
        "kullan": f"KULLAN ({say.get('uygun', 0)} adayda iş ve bütün girdi koşulları kanıtlı"
        + (f"; öndekinde istenmeyen için bilgi yok: {haric})" if haric else ")"),
        "dogrula": f"ADAY VAR, ŞUNU DOĞRULA: {ay.get('aday')}: {', '.join(ay.get('dogrula', []))}"
        + (" (README'nin tamamında kanıtı yok)" if ay.get("tam_readme") else ""),
        "parca": "PARÇASINI AL YA DA ÇATALLA (işi kanıtlı aday yok, kısmen uyan var)",
        "guclu-aday-yok": (
            f"GÜÇLÜ ADAY YOK (yargılanan {k['yargilanan']}, kanıtsız "
            f"{k['kanitsiz']}: {', '.join(k['kanitsiz_ad']) or '-'}; elenen "
            f"{say.get('elendi', 0)}; yargılanmayan {k['yargilanmayan']})"
        ),
        "belirsiz": f"BELİRSİZ ({'; '.join(h['neden'])})",
    }[h["hukum"]]
    kapsam_ = (f"kapsam: {k['kaynak']} kaynak, {k['aday']} aday, hakeme {k['havuz']}, yargılanan "
               f"{k['yargilanan']}, koşul {k['kosul']}; elenen {say.get('elendi', 0)}")  # fmt: skip
    kapsam_ += f"; bütçe dışı arama {h['butce_disi']}" if h.get("butce_disi") else ""
    kapsam_ += "".join(f"; {n}" for n in h.get("notlar", []))
    return hucre(f"Hüküm: {bas} · {kapsam_}{_ayrinti_metni(ay)}")


def _ayrinti_metni(ay: dict[str, Any]) -> str:
    if not ay:
        return ""
    adlar = (("kanitli", "kanıtlı"), ("bilinmiyor", "bilinmiyor"), ("cignenen", "çiğnenen"))
    parca = [f"{ad}: {', '.join(ay[k]) or '-'}" for k, ad in adlar]
    parca += [f"dikkat: {', '.join(ay['risk'])}"] if ay.get("risk") else []
    return f" · önde {ay['aday']}: " + "; ".join(parca)
