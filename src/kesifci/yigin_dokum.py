"""Stack Exchange softwarerecs'in kaynak dizinine indirilmesi (I-408, D3): resmî API 2.3
`/questions` (anahtarsız: IP başına günde 300 istek, sayfa 100 soru, cevaplar aynı istekte).
Süzgeç (`SUZGEC`, filters/create ile kuruldu) soru gövdesini ve cevap gövde ve puanını katar,
soru ve cevap sahibini ve son düzenleyeni çıkarır: kullanıcı adı ve kişisel alan hiç gelmez.
Soru başlığı ve gövdesinin düz metni ihtiyaç dilidir; puanı ≥ 1 cevapların bağlantıları araçtır
(`kaynak_okur.soru`). Sürdürülebilir: oluşturma tarihine göre artan, son tarih `ilerleme`
tablosunda, aynı komut kaldığı yerden sürer (sona gelince sonraki koşu yeni soruları alır). Günde
en çok `GUNLUK_AZAMI` istek (sayaç istekten önce dosyaya yazılır), `backoff` alanına uyulur,
kalan kota `KOTA_PAYI`'nın altına inince durur. Lisans CC BY-SA 4.0: atıf aday etiketinde ve
haritada (hub lisansı)."""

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


def adres(son: int) -> str:
    """`son` tarihinden (dahil: aynı saniyedeki soru yeniden yazılır, tekrar olmaz) sayfa."""
    q = {"site": SITE, "sort": "creation", "order": "asc", "min": son, "pagesize": SAYFA,
         "filter": SUZGEC}  # fmt: skip
    return f"{KOK}?{urllib.parse.urlencode(q)}"


def sayfa_yaz(b: sqlite3.Connection, veri: dict[str, Any], hub: kd.Hub) -> int:
    """Sayfadaki soruları dizine yazar (soru başına parça); en büyük oluşturma tarihini döner."""
    sorular = veri.get("items")
    son = 0
    for soru in sorular if isinstance(sorular, list) else []:
        kimlik, tarih = (soru.get(a) for a in ("question_id", "creation_date")) if isinstance(
            soru, dict) else (None, None)  # fmt: skip
        if isinstance(kimlik, int) and isinstance(tarih, int):
            kd.yaz(b, f"yigin:{kimlik}", hub, ko.soru(soru))
            son = max(son, tarih)
    return son


def indir(b: sqlite3.Connection, azami: int, hub: kd.Hub) -> str:
    """En çok `azami` istek (bugünkü sayaçla birlikte ≤ `GUNLUK_AZAMI`); her sayfa commit."""
    bugun = datetime.now(UTC).date().isoformat()
    sayac = int(_oku(b, "yigin_sayac", "0")) if _oku(b, "yigin_gun") == bugun else 0
    son, bekle, istek, kalan = int(_oku(b, "yigin_son", "0")), 0.0, 0, None
    while istek < azami and sayac < GUNLUK_AZAMI:
        uyu(max(bekle, ARALIK))
        istek, sayac = istek + 1, sayac + 1
        _yaz(b, gun=bugun, sayac=sayac)  # hata verse de istek kotadan düşer
        b.commit()
        veri = json_oku(getir(adres(son), None, GOVDE_AZAMI))
        son = max(son, sayfa_yaz(b, veri, hub))
        kalan = veri.get("quota_remaining")
        _yaz(b, son=son)
        b.commit()
        bekle = float(veri.get("backoff") or 0)
        if not veri.get("has_more") or (isinstance(kalan, int) and kalan < KOTA_PAYI):
            break  # sona gelindi (sonraki koşu yeni soruları son tarihten alır) ya da kota az
    sorular = b.execute("SELECT count(*) FROM bitti WHERE parca LIKE 'yigin:%'").fetchone()[0]
    return (f"Stack Exchange: bu koşuda {istek} istek (bugün {sayac}/{GUNLUK_AZAMI}, kalan kota "
            f"{kalan if kalan is not None else '?'}); dizinde {sorular} soru")  # fmt: skip
