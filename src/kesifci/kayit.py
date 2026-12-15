"""once-var-mi'nin kayıt eşleştirmesi (`omurga/kaynaklar.toml`): sorgunun kendi kayıtlarımızdaki
karşılığı ("Kayıtta" başlığı) ve sıralamadan sonra adayların "bizde" işareti, kalite notu ve
gösterim lisansı. Sıra ve aday kümesi değişmez."""

from datetime import UTC, datetime
from typing import Any

from omurga.kesif import ihtiyac as ki
from omurga.kesif import katalog as kc
from omurga.kesif import kaynaklari as kk
from omurga.kesif import zengin as zg
from omurga.kesif._dis import kaynaklar
from omurga.kesif.kurallar import tablo as kt
from omurga.kesif.kurallar.paket import paket_notu
from omurga.kesif.kurallar.siralama import kalite_notlari, tekil
from omurga.kesif.kurallar.temel import Aday, gecen, kelimeler

Sonuc = dict[str, Any]  # `once_var_mi.tara` çıktısı


# kayıt eşleşmesinde sayılmayan yaygın sözcükler (sözlüğün dolgusuna ek): 'tool', 'command',
# 'files' tek başına yetince alakasız kayıtlar başlığa giriyordu (pre-mortem B5)
DURAK = frozenset(
    {"command", "commands", "file", "files", "python", "cli", "app", "apps", "application"}
    | {"run", "runs", "make", "based", "written", "support", "supports", "data", "code"}
)


def kayitta_ara(veri: dict[str, Any], sorgu: str) -> list[tuple[str, str, str, str]]:
    """Önce kendi veri tabanımız: adı, url'si ya da ne_icin'i sorguya uyan kayıt ve elenenler.
    Yaygın sözcükler (`DURAK` ve sözlüğün dolgusu) sayılmaz; anlamlı sözcük kalmazsa eşleşme yok."""
    durak = DURAK | set(kk.sozluk()["dolgu"])
    sozler = [s for s in kelimeler(sorgu) if s not in durak and tekil(s) not in durak]
    if not sozler:
        return []
    esik = (len(sozler) + 1) // 2
    bulunan = []
    for e in veri["kaynak"] + veri.get("elenen", []):
        aciklama = e.get("ne_icin") or e.get("neden", "")
        metin = " ".join((e["ad"].replace("-", " "), e["url"].replace("-", " "), aciklama))
        if gecen(sozler, metin) >= esik:
            bulunan.append((e.get("durum") or "elendi", e["ad"], e["url"], aciklama))
    return bulunan


def isaretle(veri: dict[str, Any], sonuc: Sonuc) -> None:
    """Sıralamadan sonra, yalnız gösterim: "bizde" (kayıt eşleşmesi; gösterilecek ilk adaylarda
    katalogdan gelen eski ad taşındıysa yeni adıyla da), "Kayıtta" başlığına tablodaki eşleşen
    kayıtlar (yalnız gösterilen ilk `kt.GOSTERILEN` aday), belirsiz lisansa paket kaydındaki
    lisans, kalite notu. Sıra ve ad değişmez."""
    durum, satir = kaynaklar.kayit_durumu(veri), _kayit_satirlari(veri)
    ilk = [a for a in sonuc["adaylar"][: kt.GOSTERILEN] if not _eslesen(a, durum)]
    for a, yeni in zg.tasinanlar([a for a in ilk if a.get("katalog_bayat")]):
        a["tasindi"] = yeni
    bugun, gorulen = datetime.now(UTC).date(), {url for _, _, url, _ in sonuc["kayitta"]}
    for sira, a in enumerate(sonuc["adaylar"]):
        if a["lisans"] == "NOASSERTION" and a.get("paket_lisans"):
            a["lisans"] = f"{a['paket_lisans']} (paket kaydı)"
        notlar = kalite_notlari(a, bugun) + paket_notu(a) + kc.katalog_notu(a) + ki.tarif_notu(a)
        a["kalite"] = ", ".join(notlar + ([f"taşındı: {a['tasindi']}"] if a.get("tasindi") else []))
        anahtar = next(iter(_eslesen(a, durum)), None)
        a["bizde"] = durum[anahtar] if anahtar else ""
        if anahtar and sira < kt.GOSTERILEN and satir[anahtar][2] not in gorulen:
            sonuc["kayitta"].append(satir[anahtar])
            gorulen.add(satir[anahtar][2])


def _eslesen(a: Aday, durum: dict[str, str]) -> list[str]:
    """Adayın kayıtta bulunan eşleşme anahtarları: ad, bağlantı ve (taşındıysa) yeni ad."""
    yeni = [a["tasindi"].lower()] if a.get("tasindi") else []
    return [k for k in (a["ad"].lower(), kaynaklar.anahtar(a["link"]), *yeni) if k in durum]


def _kayit_satirlari(veri: dict[str, Any]) -> dict[str, tuple[str, str, str, str]]:
    """Eşleşme anahtarından "Kayıtta" satırına (durum, ad, url, ne için ya da eleme nedeni)."""
    satir = {
        kaynaklar.anahtar(k["url"]): (k["durum"], k["ad"], k["url"], k.get("ne_icin", ""))
        for k in veri.get("kaynak", [])
    }
    for e in veri.get("elenen", []):
        kayit = ("elendi", e["ad"], e["url"], e.get("neden", ""))
        satir[e["ad"].lower()] = kayit
        if e["url"]:
            satir[kaynaklar.anahtar(e["url"])] = kayit
    return satir
