"""Keşifçi'nin Markdown tablosu (saf; `omurga once-var-mi`): varsayılan ilk `GOSTERILEN` aday
(tamamı `--hepsi` ya da `--json`), her adaya tek satırlık kısaltılmış açıklama (kaynağın kendi
anlatımı; yeni istek yok). GitHub'da bulunamayan depolar (404: paketin, HN'in ya da listenin
gösterdiği, var olmayan depo) aday listesinden çıkarılır (`zengin.zenginlestir`,
`bulunamayani_cikar`); tek tek "taranamadı" satırı olmaz, yalnız çıkarılan sayısı yazılır; başka
hata satır olarak kalır. Sıra ve aday kümesi `once_var_mi.tara`'nındır, burada değişmez."""

import re
from typing import Any

from omurga.kesif.kurallar.temel import OLCULER, Aday, hucre, temiz_veri

GOSTERILEN, ACIKLAMA_SINIRI = 15, 70
SUTUNLAR = ("aday", "ne yapar", "yıldız", "son itme", "son sürüm", "lisans", "kullanım")
SUTUNLAR += ("açık kayıt", "sahip", "scorecard", "kalite notu", "kaynak", "bizde")
DEPO_YOLU = re.compile(r"repos/[^/]+/[^/]+")
ZORUNLU = ("github-arama", "model-sorgu")  # taranamazsa aday olsa da sonuç eksik
# `--json` adayında yalnız bunlar (açık izdüşüm): iç alanlar (`metin`, `rrf`, `readme*`,
# `katalog*`; güvenilmeyen tarif ve README metni) çıktıya girmez
JSON_ALANLARI = ("ad", "link", "aciklama", *OLCULER, "kalite", "kaynak", "bizde", "tarif", "dil")
JSON_ALANLARI += ("konular", "arsiv", "awesome", "indirme_ay", "bagimli", "tasindi")


def json_izdusumu(sonuc: dict[str, Any]) -> dict[str, Any]:
    """`--json` çıktısı: sonuç olduğu gibi, adaylar yalnız `JSON_ALANLARI` ile; her metin
    `temel.temizle`'den geçer (`temiz_veri`)."""
    adaylar = [{k: a[k] for k in JSON_ALANLARI if k in a} for a in sonuc["adaylar"]]
    return temiz_veri(sonuc | {"adaylar": adaylar})


def eksik_nedenleri(sonuc: dict[str, Any]) -> list[str]:
    """Sonucu eksik kılan nedenler (boşsa tam): ana kaynak GitHub araması ya da bir varyantı
    taranamadı ya da eksik döndü; model yolunun istenen bir alt sorgusu taranamadı; cümlede model
    yolu istendi ama kullanılamadı (kapatılması eksik değil); aday yokken bir kaynak taranamadı
    (anahtarında "/" olan not sayılmaz). Aday bulunması tamlık ölçütü değildir. Çağıran "yok" ile
    "bakılamadı"yı ayırsın: tablonun başına, JSON'a ve çıkış koduna gider."""
    taranamadi = sonuc["taranamadi"]
    github = [ad for ad in taranamadi if ad.split(" (")[0] in ZORUNLU]
    nedenler = [f"{ad} taranamadı" for ad in github]
    model = sonuc.get("model") or ""
    if model.startswith("model yolu kullanılamadı") and "kapalı" not in model:
        nedenler.append(model)
    if not sonuc["adaylar"]:
        nedenler += [f"{ad} taranamadı" for ad in taranamadi if "/" not in ad and ad not in github]
    return nedenler


def kisa_aciklama(aday: Aday) -> str:
    """Adayın açıklamasının ilk satırı, `ACIKLAMA_SINIRI` harfe kısaltılmış; yoksa "?"."""
    metin = " ".join(str(aday.get("aciklama") or "").split())
    if not metin or metin == "?":
        return "?"
    return metin if len(metin) <= ACIKLAMA_SINIRI else metin[: ACIKLAMA_SINIRI - 1] + "…"


def bulunamaz(neden: str) -> bool:
    """Depo okumasının notu GitHub'da bulunamadı (404) diyor mu."""
    return "404" in neden


def bulunamayan(taranamadi: dict[str, str]) -> list[str]:
    """GitHub'da olmayan (404) depo bağlantılarının anahtarları (`repos/sahip/ad`); bu depolar
    aday listesinden çıkarılmıştır."""
    return [k for k, neden in taranamadi.items() if DEPO_YOLU.fullmatch(k) and bulunamaz(neden)]


def bulunamayani_cikar(sonuc: dict[str, Any]) -> None:
    """Notlarında 404 olan depolar `sonuc["adaylar"]`dan çıkar (birleşen alt sorgu notları da)."""
    yok = {k.removeprefix("repos/").lower() for k in bulunamayan(sonuc["taranamadi"])}
    sonuc["adaylar"] = [a for a in sonuc["adaylar"] if str(a["ad"]).lower() not in yok]


def _satir(a: Aday) -> str:
    degerler = (
        f"[{a['ad']}]({a['link']})",
        kisa_aciklama(a),
        *(a.get(k, "?") for k in OLCULER),
        a.get("kalite", ""),
        ", ".join(a["kaynak"]),
        a.get("bizde", ""),
    )
    return "| " + " | ".join(hucre(d) for d in degerler) + " |"


def _alt_bilgi(sonuc: dict[str, Any], atiflar: list[str]) -> list[str]:
    yok = bulunamayan(sonuc["taranamadi"])
    satirlar = [
        "",
        "`?`: bakılmadı ya da kaynak vermedi; `yok`: kaynak boş döndü.",
        "Bakılan kaynaklar: " + hucre(", ".join(sonuc["bakilan_kaynaklar"]) or "hiçbiri"),
        *atiflar,
        "Şunlara da bakıldı (komşu konular): "
        + hucre(", ".join(f"topic:{k}" for k in sonuc.get("komsu", [])) or "yok"),
    ]
    satirlar += [hucre(sonuc["model"])] if sonuc.get("model") else []
    satirlar += [
        f"Taranamadı: {hucre(ad)} ({hucre(neden)})"
        for ad, neden in sonuc["taranamadi"].items()
        if ad not in yok
    ]
    satirlar += [f"GitHub'da bulunamayan (404), listeden çıkarılan aday: {len(yok)}"] if yok else []
    return satirlar + [
        "Uygulanamadı (kaynak sorguyu kabul etmedi ya da bu makinede yok): "
        f"{hucre(ad)} ({hucre(neden)})"
        for ad, neden in sonuc.get("uygulanamaz", {}).items()
    ]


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
    satirlar += ["", "| " + " | ".join(SUTUNLAR) + " |", "|" + "---|" * len(SUTUNLAR)]
    satirlar += [_satir(a) for a in adaylar] or ["| (aday yok) |" + " |" * (len(SUTUNLAR) - 1)]
    if len(adaylar) < len(sonuc["adaylar"]):
        satirlar.append(
            f"\nİlk {len(adaylar)} / {len(sonuc['adaylar'])} aday; tamamı: --hepsi ya da --json"
        )
    return "\n".join(satirlar + _alt_bilgi(sonuc, atiflar))
