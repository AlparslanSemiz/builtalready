"""Paket yöneticisi dizinlerinde yerel arama (saf; ağ ve önbellek `omurga/kesif/paketler.py`).
Homebrew formül ve cask dizini önbellekte durur; sorgu terimleri ad ve açıklamada aranır, terimler
dizindeki seyrekliğiyle (IDF) ağırlanır: uzun cümlede "container" gibi seçici terim "application"
gibi genel terimden ağır basar. Formülün GitHub deposu (head, homepage, kaynak adresi) çözülürse
aday depo adıyla gelir, öteki kaynaklarla tek satırda birleşir. Paketlenmiş olmak ve kurulum
sayısı kullanım kanıtıdır (kalite sinyali)."""

import math
import re

from omurga.kesif.kurallar import siralama, temel

ESIK, UZUN_ESIK, AZAMI = 0.5, 0.3, 10  # ağırlıklı ilgi eşiği (üçten çok terimde düşük); aday
BREW = "https://formulae.brew.sh"


def _depo(depo_coz: temel.DepoCoz, *adresler: object) -> str | None:
    """İlk GitHub deposu adresinden `sahip/depo` (`depo_coz`: gerçek host denetimi); yoksa None."""
    return next((d for d in map(depo_coz, adresler) if d), None)


def _sayi(metin: object) -> int:
    """Analitik sayısı ("120,345") tamsayı; okunamazsa 0."""
    rakam = re.sub(r"[,.]", "", str(metin))
    return int(rakam) if rakam.isdigit() else 0


def brew_kayitlari(
    formuller: list[dict], casklar: list[dict], kurulum: dict, depo_coz: temel.DepoCoz
) -> list[list]:
    """formula.json ve cask.json'dan sade kayıtlar: (ad, açıklama, depo, kurulum/30 gün, tür).
    `kurulum`: {"formula": analitik, "cask": analitik} (her biri `items` listeli); depo adresini
    `depo_coz` çözer."""
    sayi = {
        tur: {i.get(tur): _sayi(i.get("count")) for i in (kurulum.get(tur) or {}).get("items", [])}
        for tur in ("formula", "cask")
    }
    kayitlar = []
    for f in formuller:
        urls = f.get("urls") or {}
        adresler = ((urls.get("head") or {}).get("url"), f.get("homepage"))
        depo = _depo(depo_coz, *adresler, (urls.get("stable") or {}).get("url"))
        kurulan = sayi["formula"].get(f["name"], 0)
        kayitlar.append([f["name"], f.get("desc") or "", depo, kurulan, "formula"])
    for c in casklar:
        depo = _depo(depo_coz, c.get("homepage"), c.get("url"))
        adi = " ".join([c["token"], *(c.get("name") or [])])
        kayitlar.append([adi, c.get("desc") or "", depo, sayi["cask"].get(c["token"], 0), "cask"])
    return kayitlar


def _metin(kayit: list) -> str:
    return re.sub(r"[-_/@]", " ", f"{kayit[0]} {kayit[1]}").lower()


def yerel_ara(
    kayitlar: list[list], terim_kumeleri: list[set[str]], azami: int = AZAMI
) -> list[tuple[float, list]]:
    """Terim kümelerinin IDF ağırlıklı ilgisi eşiği geçen kayıtlar (üçten çok terimde `UZUN_ESIK`
    ve en az iki terim), (ilgi, kurulum) azalan; en çok `azami`. Her biri (ilgi, kayıt)."""
    if not terim_kumeleri or not kayitlar:
        return []
    eslesme = [
        [any(temel.gecen([t], m) for t in k) for k in terim_kumeleri] for m in map(_metin, kayitlar)
    ]
    df = [sum(e[i] for e in eslesme) for i in range(len(terim_kumeleri))]
    agirlik = [math.log((1 + len(kayitlar)) / (1 + d)) for d in df]
    toplam = sum(agirlik) or 1.0
    uzun = len(terim_kumeleri) > 3  # uzun cümle: eşik düşer ama en az iki terim eşleşmeli
    esik, en_az = (UZUN_ESIK, 2) if uzun else (ESIK, 1)
    bulunan = []
    for kayit, e in zip(kayitlar, eslesme, strict=True):
        ilgi = sum(w for w, var in zip(agirlik, e, strict=True) if var) / toplam
        if ilgi >= esik and sum(e) >= en_az:
            bulunan.append((ilgi, kayit))
    bulunan.sort(key=lambda b: (-b[0], -b[1][3]))
    return bulunan[:azami]


def brew_adayi(kayit: list, sira: int) -> dict:
    """Yerel arama kaydından aday: GitHub deposu varsa depo adıyla (birleşir), yoksa formül
    sayfasıyla. Kurulum kullanım kanıtıdır (`brew_kurulum`)."""
    ad, aciklama, depo, kurulum, tur = kayit
    kisa = ad.split()[0]
    sayfa = f"{BREW}/{tur}/{kisa}"
    aday = temel.bos_aday(*((depo, f"https://github.com/{depo}") if depo else (kisa, sayfa)))
    return aday | {
        "metin": f"{kisa} {aciklama[: temel.ACIKLAMA_AZAMI]}",
        "brew_kurulum": kurulum,
        "aciklama": aciklama or "?",
        "paketli": [f"brew {tur}"],
        "rrf": siralama.rrf(sira),
    }


def paket_notu(aday: dict) -> list[str]:
    """Kalite notuna olumlu kanıt: hangi paket yöneticisinde, kaç kurulum (ör. "brew formula:
    72.620 kurulum/30 gün"); paketli değilse boş."""
    if not aday.get("paketli"):
        return []
    kurulum = aday.get("brew_kurulum")
    sayi = f": {kurulum:,} kurulum/30 gün".replace(",", ".") if kurulum else ""
    return [f"{', '.join(aday['paketli'])}{sayi}"]
