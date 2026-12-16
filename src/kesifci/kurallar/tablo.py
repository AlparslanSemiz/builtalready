"""Keşifçi'nin Markdown tablosu (saf; `omurga once-var-mi`): varsayılan ilk `GOSTERILEN` aday
(tamamı `--hepsi` ya da `--json`), her adaya tek satırlık kısaltılmış açıklama (kaynağın kendi
anlatımı; yeni istek yok). GitHub'da bulunamayan depolar (404: paketin, HN'in ya da listenin
gösterdiği, var olmayan depo) aday listesinden çıkarılır (`zengin.zenginlestir`,
`bulunamayani_cikar`); tek tek "taranamadı" satırı olmaz, yalnız çıkarılan sayısı yazılır; başka
hata satır olarak kalır. Karar yapılandırılmış HTTP durumundandır: doğrulanmış-yok kümesi
`sonuc["bulunamayan"]` teşhis notlarından (`taranamadi`, serbest metin) ayrı taşınır. Sıra ve
aday kümesi `once_var_mi.tara`'nındır, burada değişmez."""

import re
from typing import Any

from omurga.kesif.kurallar.amac import varsayim_satiri
from omurga.kesif.kurallar.hukum import ozet_satiri
from omurga.kesif.kurallar.olcum import kaynak_notu
from omurga.kesif.kurallar.temel import OLCULER, Aday, hucre, temiz_veri, temizle
from omurga.kesif.kurallar.web_suz import tablo_bolumu

GOSTERILEN, ACIKLAMA_SINIRI = 15, 70
SUTUNLAR = ("aday", "ne yapar", "yıldız", "son itme", "son sürüm", "lisans", "kullanım")
SUTUNLAR += ("açık kayıt", "sahip", "scorecard", "kalite notu", "kaynak", "bizde")
ZORUNLU = ("github-arama", "model-sorgu")  # taranamazsa aday olsa da sonuç eksik
# `--json` adayında yalnız bunlar (açık izdüşüm): iç alanlar (`metin`, `rrf`, `readme*`,
# `katalog*`; güvenilmeyen tarif ve README metni) çıktıya girmez
JSON_ALANLARI = ("ad", "link", "aciklama", *OLCULER, "kalite", "kaynak", "bizde", "tarif", "dil")
JSON_ALANLARI += ("konular", "arsiv", "awesome", "indirme_ay", "bagimli", "tasindi", "hakem")
JSON_ALANLARI += ("listede",)  # kaynak dizininde kaç bağımsız liste (I-408)
SERBEST = re.compile(r"[\\|\[\]()<>`]")  # serbest metinde Markdown ve HTML işareti
ADRES_KODU = str.maketrans({k: f"%{ord(k):02X}" for k in " ()<>[]`|\\"})
ADIMLAR = (("oneri", "öneri"), ("web", "web"), ("hakem", "hakem"))  # model adımları, sırasıyla
DOGRULANMADI = "\nEk kanallardan, doğrulanamadı (ağ, kota ya da GitHub dışı; listeye girmedi): "


def serbest(metin: object) -> str:
    """Serbest metin hücresi (dış kaynağın adı, açıklaması, bölüm adı): `temizle`; `|`, ters bölü,
    `[ ] ( ) < >` ve ters tırnak kaçışlı: hücre bağlantı, görsel, HTML ya da kod olamaz (`hucre`
    yapılı metinde, ör. hüküm satırı, ayraçları olduğu gibi bırakır)."""
    return SERBEST.sub(r"\\\g<0>", temizle(metin))


def adres_hucresi(adres: object) -> str:
    """Markdown bağlantısının hedefi: `temizle`; bağlantıyı kıran karakterler yüzde kodlu."""
    return temizle(adres).translate(ADRES_KODU)


def json_izdusumu(sonuc: dict[str, Any]) -> dict[str, Any]:
    """`--json` çıktısı: sonuç olduğu gibi, adaylar yalnız `JSON_ALANLARI` ile; her metin
    `temel.temizle`'den geçer (`temiz_veri`)."""
    adaylar = [{k: a[k] for k in JSON_ALANLARI if k in a} for a in sonuc["adaylar"]]
    gorunen = {k: d for k, d in sonuc.items() if k != "modeller" or modeller(sonuc)}
    return temiz_veri(gorunen | {"adaylar": adaylar})


def modeller(sonuc: dict[str, Any]) -> dict[str, Any] | None:
    """Gösterilecek model aileleri (`aile.kaydet`): birden çok model adımı koştuysa ya da bir aile
    düştüyse; yalnız öneri cevap verdiyse None (aile model satırında: çıktı eskisiyle aynı)."""
    m = sonuc.get("modeller") or {}
    return m if set(m) - {"oneri"} else None


def eksik_nedenleri(sonuc: dict[str, Any]) -> list[str]:
    """Sonucu eksik kılan nedenler (boşsa tam): ana kaynak GitHub araması ya da bir varyantı
    taranamadı ya da eksik döndü; model yolunun istenen bir alt sorgusu taranamadı; cümlede model
    yolu istendi ama kullanılamadı (kapatılması eksik değil); aday yokken bir kaynak taranamadı
    (`olcum.kaynak_notu`: sınavla aynı kural; aday notu sayılmaz; ek kanalların eklediği aday,
    `ek_kanal`, sayılmaz: eksik sonuç onunla tam görünmez); taramanın eklediği nedenler önce
    (`eksik_ek`: GitHub hakkı bitti, Türkçe sorgu modelsiz). Aday bulunması tamlık ölçütü
    değildir. Çağıran "yok" ile "bakılamadı"yı ayırsın: tablonun başına, JSON'a ve çıkış koduna
    gider."""
    taranamadi = sonuc["taranamadi"]
    github = [ad for ad in taranamadi if ad.split(" (")[0] in ZORUNLU]
    nedenler = [*sonuc.get("eksik_ek", []), *(f"{ad} taranamadı" for ad in github)]
    model = sonuc.get("model") or ""
    if model.startswith("model yolu kullanılamadı") and "kapalı" not in model:
        nedenler.append(model)
    if (web := sonuc.get("web")) and web.get("eksik"):
        nedenler.append(f"web araması eksik: {web['not']}")
    if not [a for a in sonuc["adaylar"] if not a.get("ek_kanal")]:
        nedenler += [
            f"{ad} taranamadı"
            for ad in taranamadi
            if kaynak_notu(ad) and ad not in [*github, "web"]  # web yukarıda
        ]
    return nedenler


def kisa_aciklama(aday: Aday) -> str:
    """Adayın açıklamasının ilk satırı, `ACIKLAMA_SINIRI` harfe kısaltılmış; yoksa "?"."""
    metin = " ".join(str(aday.get("aciklama") or "").split())
    if not metin or metin == "?":
        return "?"
    return metin if len(metin) <= ACIKLAMA_SINIRI else metin[: ACIKLAMA_SINIRI - 1] + "…"


def bulunamayan(sonuc: dict[str, Any]) -> list[str]:
    """GitHub'da olmadığı HTTP 404 ile doğrulanmış depolar (`sahip/ad`, küçük harf;
    `zengin.zenginlestir`); bu depolar aday listesinden çıkarılmıştır."""
    return sonuc.get("bulunamayan", [])


def birlestir(sonuc: dict[str, Any], ekler: list[dict[str, Any]]) -> None:
    """Alt sorgu sonuçlarının notları (önce gelen kalır) ve doğrulanmış-yok kümesi `sonuc`a
    katılır (ürün ve sınav tabanı aynı birleşmeyi kullanır)."""
    for ek in ekler:
        for ad, neden in ek["taranamadi"].items():
            sonuc["taranamadi"].setdefault(ad, neden)
    yok = {*bulunamayan(sonuc), *(y for e in ekler for y in bulunamayan(e))}
    sonuc["bulunamayan"] = sorted(yok)


def bulunamayani_cikar(sonuc: dict[str, Any]) -> None:
    """Doğrulanmış-yok depolar `sonuc["adaylar"]`dan çıkar (birleşen alt sorgularınki de)."""
    yok = set(bulunamayan(sonuc))
    sonuc["adaylar"] = [a for a in sonuc["adaylar"] if str(a["ad"]).lower() not in yok]


def _satir(a: Aday, hakemli: bool) -> str:
    """Aday satırı: ad, açıklama ve kaynak etiketi dış kaynağın serbest metni (`serbest`), öteki
    hücreler `hucre`."""
    degerler = (
        _bag(a["ad"], a["link"]),
        serbest(kisa_aciklama(a)),
        *(hucre(_olcu(a, k)) for k in OLCULER),
        hucre(a.get("kalite", "")),
        serbest(", ".join(a["kaynak"])),
        hucre(a.get("bizde", "")),
        *([hucre(a.get("hakem", ""))] if hakemli else []),
    )
    return "| " + " | ".join(degerler) + " |"


def _bag(ad: str, link: str) -> str:
    """Bağlantılı ad (bağlantı yoksa düz ad); ad serbest metindir."""
    return f"[{serbest(ad)}]({adres_hucresi(link)})" if link else serbest(ad)


def _olcu(a: Aday, alan: str) -> object:
    """Ölçü hücresi; kullanımın yanında dizindeki liste sayısı ("N listede", I-408)."""
    deger = a.get(alan, "?")
    return f"{deger} · {a['listede']} listede" if alan == "kullanim" and a.get("listede") else deger


def _alt_bilgi(sonuc: dict[str, Any], atiflar: list[str]) -> list[str]:
    yok = bulunamayan(sonuc)
    satirlar = [
        "",
        "`?`: bakılmadı ya da kaynak vermedi; `yok`: kaynak boş döndü.",
        "Bakılan kaynaklar: " + hucre(", ".join(sonuc["bakilan_kaynaklar"]) or "hiçbiri"),
        *atiflar,
        "Şunlara da bakıldı (komşu konular): "
        + hucre(", ".join(f"topic:{k}" for k in sonuc.get("komsu", [])) or "yok"),
    ]
    satirlar += [hucre(sonuc["model"])] if sonuc.get("model") else []
    satirlar += [modeller_satiri(m)] if (m := modeller(sonuc)) else []
    satirlar += [hucre(sonuc["arama"]["ozet"])] if sonuc.get("arama") else []
    satirlar += [
        f"Taranamadı: {hucre(ad)} ({hucre(neden)})"
        for ad, neden in sonuc["taranamadi"].items()
        if ad.removeprefix("repos/").lower() not in yok
    ]
    satirlar += [f"GitHub'da bulunamayan (404), listeden çıkarılan aday: {len(yok)}"] if yok else []
    return satirlar + [
        "Uygulanamadı (kaynak sorguyu kabul etmedi ya da bu makinede yok): "
        f"{hucre(ad)} ({hucre(neden)})"
        for ad, neden in sonuc.get("uygulanamaz", {}).items()
    ]


def modeller_satiri(modeller: dict[str, Any]) -> str:
    """Adım başına cevap veren model ailesi ve düşenlerin nedeni, tek satır (`aile.kaydet`)."""
    satir = "Modeller: " + " · ".join(f"{ad} {modeller[a]}" for a, ad in ADIMLAR if a in modeller)
    if dusen := modeller.get("dusen"):
        satir += " · düşen: " + "; ".join(f"{ad} ({dusen[a]})" for a, ad in ADIMLAR if a in dusen)
    return hucre(satir)


def tablo(sonuc: dict[str, Any], atiflar: list[str], hepsi: bool = False) -> str:
    """Markdown tablosu (ilk `GOSTERILEN` aday; `hepsi` ile tamamı) ve altında bakılan, taranamayan
    kaynaklar; `atiflar` veri kaynağı atıf satırları. Sonuç eksikse en üstte "SONUÇ EKSİK: …"."""
    eksik = eksik_nedenleri(sonuc)
    satirlar = [f"SONUÇ EKSİK: {hucre('; '.join(eksik))}", ""] if eksik else []
    satirlar += [f"Aranan: {hucre(sonuc['aranan'])}", "", "Kayıtta (omurga/kaynaklar.toml):"]
    kayit = [
        f"- {hucre(d)}: [{hucre(a)}]({hucre(u)}) {hucre(n)}" for d, a, u, n in sonuc["kayitta"]
    ]
    satirlar += kayit or ["- eşleşen kayıt yok"]
    adaylar = sonuc["adaylar"] if hepsi else sonuc["adaylar"][:GOSTERILEN]
    if varsayim := varsayim_satiri(sonuc.get("varsayimlar") or []):  # araç sormaz, yazar
        satirlar += ["", hucre(varsayim)]
    hakemli = "hakem" in sonuc  # deney T4: hüküm satırı ve hakem sütunu
    satirlar += ["", ozet_satiri(sonuc["hakem"])] if hakemli else []
    sutun = (*SUTUNLAR, "hakem") if hakemli else SUTUNLAR
    satirlar += ["", "| " + " | ".join(sutun) + " |", "|" + "---|" * len(sutun)]
    satirlar += [_satir(a, hakemli) for a in adaylar] or [
        "| (aday yok) |" + " |" * (len(sutun) - 1)
    ]
    if len(adaylar) < len(sonuc["adaylar"]):
        satirlar.append(
            f"\nİlk {len(adaylar)} / {len(sonuc['adaylar'])} aday; tamamı: --hepsi ya da --json"
        )
    if dogrulanmadi := sonuc.get("dogrulanmadi"):  # I-409: yuvaya yalnız doğrulanan girer
        satirlar.append(DOGRULANMADI + ", ".join(_bag(d["ad"], d["link"]) for d in dogrulanmadi))
    web = [f"\n{tablo_bolumu(sonuc['web'])}"] if "web" in sonuc else []  # T7: web'den gelenler
    return "\n".join(satirlar + _alt_bilgi(sonuc, atiflar) + web)
