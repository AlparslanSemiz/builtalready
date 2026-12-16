"""Altın sorgu setinde ölçüm (saf; `omurga once-var-mi --olc`): ilk 10 isabeti, soru durumu
(geçti, kaçtı, ölçülemedi), bulan ve kaçıran kaynak, koşu kararı (yalnız çekirdek)."""

from collections.abc import Iterable
from typing import Any

from omurga.kesif.kurallar.temel import Aday, hucre, temizle


def isabet(adaylar: list[Aday], kabul: Iterable[str], ilk: int = 10) -> tuple[int, Aday] | None:
    """İlk `ilk` adayda kabul edilen ilk cevabın (sıra, aday) çifti; yoksa None."""
    kabuller = {k.lower() for k in kabul}
    for sira, a in enumerate(adaylar[:ilk], 1):
        if a["ad"].lower() in kabuller:
            return sira, a
    return None


def kaynak_notu(ad: str) -> bool:
    """`taranamadi` anahtarı kaynak düzeyinde mi (sonucu eksik kılabilir; tablo ve sınav aynı
    kural): parantezli ayrıntıdan önceki ad "/" taşımaz. Aday ve yan notların adı "/" taşır
    (`repos/…`, `ecosyste.ms/…`, `deps.dev/…`, `…/önbellek`, `ihtiyaç-metni/dosya`); parantezdeki
    serbest metin (model sorgusu) türü değiştirmez."""
    return "/" not in ad.split(" (", 1)[0]


def eksik_kaynaklar(sonuc: dict[str, Any]) -> list[str]:
    """Taranamayan kaynaklar (`kaynak_notu`; "repos/x" gibi aday notu değil): varsa
    ölçülemez."""
    return [k for k in sonuc["taranamadi"] if kaynak_notu(k)]


def _kaynak_adi(etiket: str) -> str:
    return etiket.split(" (", 1)[0]


def degerlendir(sorgu: dict[str, Any], sonuc: dict[str, Any]) -> tuple[str, bool, list[str]]:
    """Bir altın sorgunun durumu ve tablo satırı. Durum: kabul edilen cevap ilk 10'da ise `gecti`
    (bir kaynak taranamasa da); yoksa en az bir kaynak taranamadıysa `olculemedi`, hepsi
    tarandıysa `kacti`. Bulan kaynak: cevap o kaynağın adaylarında herhangi bir sırada. Kalite
    (I-398): kabul listesinin ilki en iyi cevaptır; sırası ve ilk 3'te mi ayrıca döner."""
    kabuller = {k.lower() for k in sorgu["kabul"]}
    bulan = {
        _kaynak_adi(e) for a in sonuc["adaylar"] if a["ad"].lower() in kabuller for e in a["kaynak"]
    }
    tutan = isabet(sonuc["adaylar"], sorgu["kabul"])
    durum = "gecti" if tutan else ("olculemedi" if eksik_kaynaklar(sonuc) else "kacti")
    adlar = [a["ad"].lower() for a in sonuc["adaylar"]]
    en_iyi = sorgu["kabul"][0].lower()
    sira = adlar.index(en_iyi) + 1 if en_iyi in adlar else None
    return (
        durum,
        bool(sira and sira <= 3),
        [
            sorgu["metin"],
            f"✓ {tutan[0]}. {tutan[1]['ad']}" if tutan else DURUM[durum],
            f"{sira}." if sira else "-",
            ", ".join(sorted(bulan)) or "-",
            ", ".join(k for k in sonuc["bakilan_kaynaklar"] if k not in bulan) or "-",
            ", ".join(sonuc["taranamadi"]) or "-",
        ],
    )


def olcum_raporu(sonuclar: Iterable[tuple[dict[str, Any], dict[str, Any]]]) -> tuple[str, int]:
    """(altın sorgu, tara sonucu) çiftlerinden Markdown rapor ve koşu kararı (yalnız çekirdek):
    hepsi geçtiyse GEÇER (0), en az biri kaçtıysa KALDI (1), kaçan yok ama ölçülemeyen varsa
    ÖLÇÜLEMEDİ (2; yeniden koşulur). Çekirdek dışı ayrı bölümdür, karara girmez."""
    metin, karar = [], ("GEÇER", 0)
    for baslik, cekirdek in (("Çekirdek", True), ("Çekirdek dışı (karara girmez)", False)):
        grup = [degerlendir(s, r) for s, r in sonuclar if s["cekirdek"] is cekirdek]
        sayi = {d: sum(g[0] == d for g in grup) for d in DURUM}
        ozet = ", ".join(f"{n} {DURUM[d]}" for d, n in sayi.items() if n and d != "gecti")
        ilk3 = sum(g[1] for g in grup)
        metin += [
            f"### {baslik}: ilk 10: {sayi['gecti']}/{len(grup)} · ilk 3 (en iyi cevap): "
            f"{ilk3}/{len(grup)}" + (f" ({ozet})" if ozet else "")
        ]
        metin += ["", BASLIK, "|---|---|---|---|---|---|"]
        metin += ["| " + " | ".join(hucre(h) for h in g[2]) + " |" for g in grup]
        metin.append("")
        if cekirdek:
            kacan = [g[2][0] for g in grup if g[0] != "gecti"]
            if sayi["kacti"] or not grup:
                karar = ("KALDI", 1)
            elif sayi["olculemedi"]:
                karar = ("ÖLÇÜLEMEDİ", 2)
            ek = f" (geçmeyen: {temizle('; '.join(kacan))})" if kacan else ""
            metin.insert(0, f"Karar: {karar[0]}{ek}\n")
    return "\n".join(metin).rstrip(), karar[1]


DURUM = {"gecti": "geçti", "kacti": "✗ kaçtı", "olculemedi": "? ölçülemedi"}
BASLIK = "| sorgu | ilk 10 | en iyi cevap | bulan kaynak | kaçıran kaynak | taranamadı |"


DUSTU = "model yolu kullanılamadı: "


def model_durumu(sonuclar: Iterable[dict[str, Any]]) -> tuple[int, list[str]]:
    """Model yolunun kullanıldığı cümle sayısı ve düştüğü cümlelerin nedenleri."""
    durumlar = [str(s.get("model") or "") for s in sonuclar]
    kullanildi = sum(d.startswith("model yolu (") for d in durumlar)
    return kullanildi, [d.removeprefix(DUSTU) for d in durumlar if d.startswith(DUSTU)]


def model_ozeti(sonuclar: Iterable[dict[str, Any]], acik: bool) -> str:
    """`--olc` başlığı: model yolunun gerçek durumu (kaç cümlede kullanıldı, kaçında düştü ve
    neden); açıkken hepsi düştüyse başlık bunu söyler (taban sonucu "model açık" görünmesin)."""
    if not acik:
        return "Model yolu: kapalı (--modelsiz)"
    kullanildi, dusen = model_durumu(sonuclar)
    nedenler = f" ({temizle('; '.join(sorted(set(dusen))))[:200]})" if dusen else ""
    if dusen and not kullanildi:
        return f"Model yolu: açık AMA HİÇ KULLANILAMADI, {len(dusen)} cümlede düştü{nedenler}"
    return (
        f"Model yolu: açık; {kullanildi} cümlede kullanıldı, {len(dusen)} cümlede düştü{nedenler}"
    )
