"""Stack Exchange softwarerecs'in kaynak dizinine indirilmesi (I-408, D3): resmî API 2.3
`/questions` (anahtarsız: IP başına günde 300 istek, sayfa 100 soru, cevaplar aynı istekte).
Süzgeç (`SUZGEC`, filters/create ile kuruldu) soru gövdesini ve cevap gövde ve puanını katar,
soru ve cevap sahibini ve son düzenleyeni çıkarır: kullanıcı adı ve kişisel alan hiç gelmez.
Soru başlığı ve gövdesinin düz metni ihtiyaç dilidir; puanı ≥ 1 cevapların bağlantıları araçtır
(`kaynak_okur.soru`). Sürdürülebilir: oluşturma tarihine göre artan, son tarih `ilerleme`
tablosunda, aynı komut kaldığı yerden sürer (sona gelince sonraki koşu yeni soruları alır). Ayda
bir, sonradan cevaplanan eski sorular için son etkinlik tarihine göre küçük yeniden tarama
(`ETKIN_ARALIK`, `ETKIN_AZAMI`). Günde
en çok `GUNLUK_AZAMI` istek (sayaç istekten önce dosyaya yazılır), `backoff` alanına uyulur,
kalan kota `KOTA_PAYI`'nın altına inince durur. Lisans CC BY-SA 4.0: atıf aday etiketinde ve
haritada (hub lisansı)."""

import dataclasses
import sqlite3
import time
import urllib.parse
from datetime import UTC, datetime
from typing import Any

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_okur as ko
from omurga.kesif._dis import getir, json_oku

KOK = "https://api.stackexchange.com/2.3/questions"
SITE, HUB = "softwarerecs", "softwarerecs.stackexchange.com"
SUZGEC = (
    "!FuhdUmAz2O0QhWsN-hULrqFBHu"  # +question.body, answers, answer.body/score; −owner, −editor
)
GUNLUK_AZAMI, KOTA_PAYI, SAYFA = 280, 10, 100
ETKIN_ARALIK, ETKIN_AZAMI = 30 * 86_400, 20  # sn: etkinlik imleci bu kadar geride; koşu başına
SIRA = {"son": ("creation", "creation_date"), "etkin": ("activity", "last_activity_date")}
GOVDE_AZAMI, ARALIK = 16 << 20, 0.5  # bayt; istekler arası en az bekleme (sn)
uyu = time.sleep  # sınamada sahtesi konur


def _oku(b: sqlite3.Connection, anahtar: str, varsayilan: str = "") -> str:
    satir = b.execute("SELECT deger FROM ilerleme WHERE anahtar = ?", (anahtar,)).fetchone()
    return str(satir[0]) if satir else varsayilan


def _yaz(b: sqlite3.Connection, **degerler: object) -> None:
    b.executemany(
        "INSERT OR REPLACE INTO ilerleme VALUES (?, ?)",
        [(f"yigin_{a}", str(d)) for a, d in degerler.items()],
    )


def adres(son: int, sira: str = "creation") -> str:
    """`son` tarihinden (dahil: aynı saniyedeki soru yeniden yazılır, tekrar olmaz) `sira`ya
    (oluşturma ya da etkinlik tarihi) göre artan sayfa."""
    q = {"site": SITE, "sort": sira, "order": "asc", "min": son, "pagesize": SAYFA,
         "filter": SUZGEC}  # fmt: skip
    return f"{KOK}?{urllib.parse.urlencode(q)}"


def sayfa_yaz(b: sqlite3.Connection, veri: dict[str, Any], hub: kd.Hub, alan: str) -> int:
    """Sayfadaki soruları dizine yazar (soru başına parça; yeniden yazılan yerinde tazelenir);
    `alan` tarihinin (oluşturma ya da son etkinlik) en büyüğünü döner."""
    sorular = veri.get("items")
    son = 0
    for soru in sorular if isinstance(sorular, list) else []:
        kimlik, tarih = (soru.get(a) for a in ("question_id", alan)) if isinstance(
            soru, dict) else (None, None)  # fmt: skip
        if isinstance(kimlik, int) and isinstance(tarih, int):
            kd.yaz(b, f"yigin:{kimlik}", hub, ko.soru(soru))
            son = max(son, tarih)
    return son


@dataclasses.dataclass
class Kota:
    """Koşunun istek durumu: bugünkü sayaç (dosyada), bu koşudaki istek ve sınırı (taramaya göre),
    bekleme, kalan kota."""

    gun: str
    sayac: int
    sinir: int = 0
    istek: int = 0
    bekle: float = 0.0
    kalan: object = None

    def yer_var(self) -> bool:
        """Koşunun sınırı, günlük sınır ve kalan kota payı bir istek daha veriyor mu."""
        az = isinstance(self.kalan, int) and self.kalan < KOTA_PAYI
        return self.istek < self.sinir and self.sayac < GUNLUK_AZAMI and not az


def _tara(b: sqlite3.Connection, hub: kd.Hub, imlec: str, kota: Kota) -> None:
    """`imlec` (`SIRA`: oluşturma ya da etkinlik) tarihinden sayfa sayfa, `kota` izin verdikçe; her
    sayfa commit. Sona gelince durur."""
    sira, alan = SIRA[imlec]
    son = int(_oku(b, f"yigin_{imlec}", "0"))
    while kota.yer_var():
        uyu(max(kota.bekle, ARALIK))
        kota.istek, kota.sayac = kota.istek + 1, kota.sayac + 1
        _yaz(b, gun=kota.gun, sayac=kota.sayac)  # hata verse de istek kotadan düşer
        b.commit()
        veri = json_oku(getir(adres(son, sira), None, GOVDE_AZAMI))
        son = max(son, sayfa_yaz(b, veri, hub, alan))
        _yaz(b, **{imlec: son})
        b.commit()
        kota.kalan, kota.bekle = veri.get("quota_remaining"), float(veri.get("backoff") or 0)
        if not veri.get("has_more"):
            break  # sona gelindi (sonraki koşu bu tarihten sürer)


def indir(b: sqlite3.Connection, azami: int, hub: kd.Hub, simdi: int | None = None) -> str:
    """En çok `azami` istek (bugünkü sayaçla birlikte ≤ `GUNLUK_AZAMI`). Etkinlik imleci
    `ETKIN_ARALIK`tan eskiyse önce yeniden tarama (en çok `ETKIN_AZAMI`), sonra yeni sorular. İlk
    koşu imleci şimdiye koyar (o ana dek indirilen güncel)."""
    simdi = simdi or int(time.time())
    bugun = datetime.now(UTC).date().isoformat()
    kota = Kota(bugun, int(_oku(b, "yigin_sayac", "0")) if _oku(b, "yigin_gun") == bugun else 0)
    if not (etkin := int(_oku(b, "yigin_etkin", "0"))):
        _yaz(b, etkin=simdi)
    elif simdi - etkin >= ETKIN_ARALIK:
        kota.sinir = min(azami, ETKIN_AZAMI)
        _tara(b, hub, "etkin", kota)
    kota.sinir = azami
    _tara(b, hub, "son", kota)
    b.commit()
    sorular = b.execute("SELECT count(*) FROM bitti WHERE parca LIKE 'yigin:%'").fetchone()[0]
    kalan = kota.kalan if kota.kalan is not None else "?"
    return (f"Stack Exchange: bu koşuda {kota.istek} istek (bugün {kota.sayac}/{GUNLUK_AZAMI}, "
            f"kalan kota {kalan}); dizinde {sorular} soru")  # fmt: skip
