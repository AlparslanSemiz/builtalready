"""Stack Exchange dökümü: kaldığı tarihten sürer, günlük sınırı ve kalan kotayı aşmaz, `backoff`'a
uyar, sayaç istekten önce yazılır (hata da sayılır), sona gelince durur. Ağ sahte."""

import contextlib
import json
import urllib.parse

import pytest

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_kur as kur
from omurga.kesif import yigin_dokum as yd
from omurga.kesif._dis import Taranamadi

HUB = kd.Hub(yd.HUB, "https://softwarerecs.stackexchange.com", "k", "CC-BY-SA-4.0")


def _soru(no: int) -> dict:
    return {"question_id": no, "creation_date": 1000 + no, "last_activity_date": 5000 + no,
            "title": f"need {no}", "body": "b",
            "link": f"https://softwarerecs.stackexchange.com/questions/{no}",
            "answers": [{"score": 1, "body": f'<a href="https://t{no}.x">T</a>'}]}  # fmt: skip


@pytest.fixture
def ortam(monkeypatch, tmp_path):
    """Sahte API (her istek iki soru; `durum` kalan kota, `backoff` ve sona gelişi yönetir)."""
    durum = {"istek": [], "bekleme": [], "kalan": 100, "has_more": True, "backoff": None}

    def getir(url, *_):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        son = int(q["min"][0])
        durum["istek"].append(son if q["sort"] == ["creation"] else ("etkinlik", son))
        no = len(durum["istek"]) * 2
        return json.dumps(
            {
                "items": [_soru(no - 1), _soru(no)],
                "has_more": durum["has_more"],
                "quota_remaining": durum["kalan"],
                "backoff": durum["backoff"],
            }
        )

    monkeypatch.setattr(yd, "getir", getir)
    monkeypatch.setattr(yd, "uyu", durum["bekleme"].append)
    with contextlib.closing(kur.ac(tmp_path / "d.db")) as b:
        yield b, durum


def test_kaldigi_yerden_surer_ve_satir_yazar(ortam):
    b, durum = ortam
    assert "2 istek" in yd.indir(b, 2, HUB)
    yd.indir(b, 1, HUB)
    assert durum["istek"] == [0, 1002, 1004]  # son tarih dahil: aynı soru yerinde yeniden yazılır
    assert b.execute("SELECT count(*) FROM bitti").fetchone()[0] == 6
    adlar = {r[0] for r in b.execute("SELECT ad FROM satir")}
    assert {"need 1", "T"} <= adlar


def test_gunluk_sinir_kota_backoff_ve_son(ortam):
    b, durum = ortam
    yd._yaz(b, gun=yd.datetime.now(yd.UTC).date().isoformat(), sayac=yd.GUNLUK_AZAMI - 1)
    yd.indir(b, 50, HUB)
    assert len(durum["istek"]) == 1  # günlük sınır
    yd._yaz(b, gun="2000-01-01")  # yeni gün: sayaç sıfırlanır
    durum["kalan"], durum["backoff"] = yd.KOTA_PAYI - 1, 7
    yd.indir(b, 50, HUB)
    assert len(durum["istek"]) == 2  # kota payının altında durdu
    durum["kalan"] = 100
    yd._yaz(b, gun="2000-01-02")
    yd.indir(b, 2, HUB)
    assert durum["bekleme"][-1] == 7  # aynı koşuda sonraki istek backoff kadar bekler
    durum["has_more"] = False
    yd.indir(b, 50, HUB)
    assert len(durum["istek"]) == 5  # sona geldi


def test_hatali_istek_de_sayilir(ortam, monkeypatch):
    b, _ = ortam

    def kopuk(*_):
        raise Taranamadi("HTTP 500")

    monkeypatch.setattr(yd, "getir", kopuk)
    with pytest.raises(Taranamadi):
        yd.indir(b, 5, HUB)
    assert yd._oku(b, "yigin_sayac") == "1"


def test_sonradan_cevaplanan_soru_ayda_bir_etkinlige_gore_yeniden_taranir(ortam):
    """İlk koşu imleci şimdiye koyar (indirilen her şey bugüne dek güncel); imleç `ETKIN_ARALIK`
    kadar geride kalınca etkinlik tarihine göre artan küçük tarama (en çok `ETKIN_AZAMI` istek)
    soruları yeniden yazar, sonra yeni sorular."""
    b, durum = ortam
    yd.indir(b, 1, HUB, simdi=4000)
    yd.indir(b, 1, HUB, simdi=4000 + yd.ETKIN_ARALIK - 1)
    assert durum["istek"] == [0, 1002]  # ay dolmadı: yalnız yeni sorular
    durum["has_more"] = False
    yd.indir(b, 5, HUB, simdi=4000 + yd.ETKIN_ARALIK)
    assert durum["istek"][2:] == [("etkinlik", 4000), 1004]
    assert yd._oku(b, "yigin_etkin") == "5006"  # sonraki ay buradan


def test_etkinlik_taramasi_kosu_basina_kucuk(ortam, monkeypatch):
    b, durum = ortam
    yd.indir(b, 0, HUB, simdi=4000)
    monkeypatch.setattr(yd, "ETKIN_AZAMI", 1)
    yd.indir(b, 3, HUB, simdi=4000 + yd.ETKIN_ARALIK)
    assert durum["istek"] == [("etkinlik", 4000), 0, 1004]  # kalanı yeni sorulara
