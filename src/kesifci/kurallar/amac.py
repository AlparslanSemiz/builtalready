"""Amaç belirtimi (saf; tur 10 T1-T3, şema `omurga/sema/kesif_amac.json`): tek model çağrısının
verdiği belirtim ile çağıranın verdiği amacın (`--amac`, `--kisit`, `--haric`, `--bicim`,
`--ihtiyac-json`) birleşimi, varsayımlar ve hakemin koşul listesi. Çağıranın verdiği her koşul
`kaynak = "girdi"`dir; model kendi koşulunu "girdi" (metinde açıkça yazıyor) ya da "varsayim"
(çıkardı) diye işaretler. İstenmeyenler (`must_not`) aramaya girmez (`dislanan`); yalnız eleme ve
yargıda kullanılır. "Kim için" ve "başarı ölçütü" alanı yoktur; araç soru sorup beklemez,
varsayımını yazar."""

import re
from typing import Any

BICIMLER = ("cli", "kutuphane", "servis", "eylem", "uygulama", "fark_etmez")
BICIM_METNI = {  # hakem koşulu (İngilizce; aday metniyle karşılaştırılır)
    "cli": "is a command-line tool",
    "kutuphane": "is a library used from code",
    "servis": "is a long-running service or server",
    "eylem": "is a CI action (e.g. a GitHub Action)",
    "uygulama": "is an end-user application",
}
LISTELER = ("must", "must_not")
SECIMLER = ("dil", "ortam")
Amac = dict[str, Any]
Kosul = dict[str, str]  # tur ("must" | "must_not"), metin, kaynak


def bos() -> Amac:
    """Hiçbir şey bilinmezken belirtim: biçim fark etmez, koşul yok."""
    return {
        "is": "",
        "bicim": {"deger": "fark_etmez", "kaynak": "varsayim"},
        **{a: {"deger": "", "kaynak": "varsayim"} for a in SECIMLER},
        **{a: [] for a in (*LISTELER, "anchors", "queries", "names")},
    }


def girdiden(veri: dict[str, Any]) -> Amac:
    """Çağıranın verdiği (kısmi) amacı şema biçimine getirir: eksik alan boş, dize koşul nesneye,
    her koşulun kaynağı "girdi" (çağıranın beyanı varsayım olamaz). Sonuç şemayla denetlenir
    (`amac.girdi_coz`); burada tür denetimi yok."""
    sonuc = bos()
    if isinstance(veri.get("is"), str):
        sonuc["is"] = veri["is"]
    for alan in ("bicim", *SECIMLER):
        if (deger := veri.get(alan)) is not None:
            deger = deger.get("deger") if isinstance(deger, dict) else deger
            sonuc[alan] = {"deger": deger, "kaynak": "girdi"}
    for alan in LISTELER:
        sonuc[alan] = [
            {"metin": k.get("metin") if isinstance(k, dict) else k, "kaynak": "girdi"}
            for k in veri.get(alan) or []
        ]
    for alan in ("anchors", "queries", "names"):
        sonuc[alan] = list(veri.get(alan) or [])
    return sonuc


def verildi_mi(girdi: Amac, alan: str) -> bool:
    """Çağıran bu alanı verdi mi (boş değer verilmemiş sayılır)."""
    deger = girdi[alan]
    if alan == "bicim":  # "fark_etmez" de çağıranın kararıdır: model biçim varsayamaz
        return deger["kaynak"] == "girdi"
    if alan in SECIMLER:
        return bool(deger["deger"])
    return bool(deger)


def birlestir(model: dict[str, Any] | None, girdi: Amac | None) -> Amac:
    """Modelin belirtimi (eski şemadaysa yalnız sorgu ve ad) ile çağıranınki: çağıranın verdiği
    tekil alan modelinkini ezer; listelerde önce çağıranınki, sonra modelin tekrar etmeyenleri."""
    sonuc = bos() | {k: v for k, v in (model or {}).items() if k in bos()}
    if girdi is None:
        return sonuc
    for alan in ("is", "bicim", *SECIMLER):
        if verildi_mi(girdi, alan):
            sonuc[alan] = girdi[alan]
    for alan in (*LISTELER, "anchors", "queries", "names"):
        anahtar = (lambda o: norm(o["metin"])) if alan in LISTELER else norm
        gorulen = {anahtar(o) for o in girdi[alan]}
        sonuc[alan] = girdi[alan] + [o for o in sonuc[alan] if anahtar(o) not in gorulen]
    return sonuc


def norm(metin: str) -> str:
    """Karşılaştırma biçimi: küçük harf, noktalama ve biçim işaretleri boşluk, tek boşluk
    (koşul tekrarı ve hakemin alıntı denetimi aynı biçimde)."""
    return " ".join(re.sub(r"[\W_]+", " ", metin.casefold()).split())


def sigdir(amac: Amac, sinir: dict[str, int]) -> tuple[Amac, int]:
    """Listeleri şema tavanına sığdırır, sondan keser; (belirtim, düşen koşul sayısı: `must`,
    `must_not`). `birlestir` çağıranın öğelerini başa koyar ve çağıranınki tavanı aşamaz
    (`amac.girdi_coz`): kesilen yalnız modelin öğeleridir, model "girdi" işaretlese de."""
    sonuc = {**amac, **{alan: amac[alan][:azami] for alan, azami in sinir.items()}}
    return sonuc, sum(len(amac[a]) - len(sonuc[a]) for a in LISTELER if a in sinir)


def dislanan(amac: Amac) -> list[str]:
    """İstenmeyenlerin metni (arama sorgularından ayıklanır, `kosul.dislamasiz`)."""
    return [k["metin"] for k in amac["must_not"]]


def _istenmiyor(deger: str, must_not: list[Kosul]) -> bool:
    """Değer istenmeyenlerde de geçiyor mu: "Python denetleyicisi, Python'la yazılmamış" cümlesinde
    model Python'u hem istenen dil hem istenmeyen yazıyor; açık dışlama geçerlidir."""
    kalip = rf"(?<!\w){re.escape(deger.casefold())}(?!\w)"
    return any(re.search(kalip, k["metin"].casefold()) for k in must_not)


def kosullar(amac: Amac) -> list[Kosul]:
    """Hakemin koşulları: olmazsa olmazlar, biçim (fark etmez değilse), dil, ortam, istenmeyenler;
    hepsi kaynağıyla. Sayı kesilmez; belirtim yoksa koşul da yok (cümle tek koşul yapılmaz)."""
    zorunlu = [k | {"tur": "must"} for k in amac["must"]]
    if (b := amac["bicim"])["deger"] in BICIM_METNI:
        zorunlu.append({"tur": "must", "metin": BICIM_METNI[b["deger"]], "kaynak": b["kaynak"]})
    for alan, kalip in (("dil", "written in {}"), ("ortam", "runs on {}")):
        if (s := amac[alan])["deger"] and not _istenmiyor(s["deger"], amac["must_not"]):
            metin = kalip.format(s["deger"])
            zorunlu.append({"tur": "must", "metin": metin, "kaynak": s["kaynak"], "alan": alan,
                            "deger": s["deger"]})  # fmt: skip
    return zorunlu + [k | {"tur": "must_not"} for k in amac["must_not"]]


def varsayimlar(amac: Amac, is_girdi: bool = False) -> list[dict[str, str]]:
    """Modelin varsaydıkları (`--json` `varsayimlar`): iş yorumu (çağıran vermediyse), biçim,
    dil, ortam, olmazsa olmaz ve istenmeyen; her biri {"alan", "metin"}."""
    sonuc = [{"alan": "is", "metin": amac["is"]}] if amac["is"] and not is_girdi else []
    for alan in ("bicim", *SECIMLER):
        s = amac[alan]
        if s["kaynak"] == "varsayim" and s["deger"] not in ("", "fark_etmez"):
            sonuc.append({"alan": alan, "metin": s["deger"]})
    for alan in LISTELER:
        sonuc += [{"alan": alan, "metin": k["metin"]} for k in amac[alan] if k["kaynak"] != "girdi"]
    return sonuc


ETIKET = {"is": "iş", "bicim": "biçim", "dil": "dil", "ortam": "ortam", "must": "olmalı",
          "must_not": "olmamalı", "not": "not"}  # fmt: skip


def varsayim_satiri(varsayim: list[dict[str, str]]) -> str:
    """Tablonun üstündeki tek satır; varsayım yoksa boş."""
    if not varsayim:
        return ""
    return "Varsayım: " + "; ".join(f"{ETIKET[v['alan']]}: {v['metin']}" for v in varsayim)
