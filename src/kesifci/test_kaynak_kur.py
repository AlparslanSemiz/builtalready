"""Kaynak dizini kurucusu: kopya dosyada kurar ve bitince yerine koyar (ürün eski dizini okumayı
sürdürür; kesinti, beklenmeyen hata ya da disk dolması eldeki dizini bozmaz, yarım iş sürer),
disk ve boyut sınırı."""

import argparse
import contextlib
import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_dizinle as dz
from omurga.kesif import kaynak_kur as kur
from omurga.kesif.conftest import kaynak_satiri as _s
from omurga.kesif.kaynak_okur import Satir


def _hublar(*adlar):
    return [{"ad": ad, "bicim": "x", "lisans": ""} for ad in adlar]


def _arg(tmp_path):
    cikis, katalog = tmp_path / "dizin.db", tmp_path / "katalog-yok.db"
    return argparse.Namespace(
        hub=None, istek=0, yigin=0, tazele=False, cikis=cikis, katalog=katalog
    )


def _sahte(monkeypatch, hublar, ara=lambda *_: None):
    """Sahte hub'lar: her biri tek parça yazar (yazılmışsa atlar: artımlı); `ara(b, hub)` yazmadan
    önce çağrılır."""

    def topla(b, hub, *_):
        if b.execute("SELECT 1 FROM bitti WHERE parca = ?", (hub["ad"],)).fetchone():
            return []
        ara(b, hub)
        satir = _s("Backup", hub["ad"], f"https://github.com/o/{hub['ad']}", "backup")
        kd.yaz(b, hub["ad"], kd.Hub(hub["ad"], "https://h", hub["ad"], ""), [satir])
        b.commit()
        return []

    monkeypatch.setattr(kur, "hublar", lambda *_: hublar)
    monkeypatch.setattr(kur, "topla", topla)


def _ozet(yol):
    return hashlib.sha256(yol.read_bytes()).hexdigest()


def _kurulu(monkeypatch, tmp_path):
    arg = _arg(tmp_path)
    _sahte(monkeypatch, _hublar("h0", "h1", "h2"))
    kur.kur(arg)
    return arg, _ozet(arg.cikis)


def test_kurulum_kopyada_urun_eski_dizini_okumayi_surdurur(monkeypatch, tmp_path):
    arg, _ = _kurulu(monkeypatch, tmp_path)
    goruldu = []

    def ara(*_):  # kurulum sürerken ürünün sorgusu eski (tam) dizinden
        goruldu.append([a["ad"] for a in kd.aday_listesi("backup", yol=arg.cikis)])

    _sahte(monkeypatch, _hublar("h0", "h1", "h2", "h3"), ara)
    kur.kur(arg)
    assert goruldu == [["o/h0", "o/h1", "o/h2"]]
    assert len(kd.aday_listesi("backup", yol=arg.cikis)) == 4
    assert not kur.kopya_yolu(arg.cikis).exists()


@pytest.mark.parametrize("hata", [sqlite3.OperationalError("database or disk is full"),
                                  KeyboardInterrupt()])  # fmt: skip
def test_kesinti_eldeki_dizini_bozmaz_yarim_is_surer(monkeypatch, tmp_path, hata):
    arg, once = _kurulu(monkeypatch, tmp_path)

    def ara(_b, hub):
        if hub["ad"] == "h4":
            raise hata

    _sahte(monkeypatch, _hublar("h0", "h1", "h2", "h3", "h4"), ara)
    with pytest.raises(type(hata)):
        kur.kur(arg)
    assert _ozet(arg.cikis) == once and kur.kopya_yolu(arg.cikis).exists()
    yazilan = []
    _sahte(
        monkeypatch, _hublar("h0", "h1", "h2", "h3", "h4"), lambda _b, h: yazilan.append(h["ad"])
    )
    kur.kur(arg)  # kaldığı yerden: h3 yeniden indirilmez
    assert yazilan == ["h4"] and len(kd.aday_listesi("backup", yol=arg.cikis)) == 5


def test_disk_yetmezse_baslamadan_durur(monkeypatch, tmp_path):
    arg, once = _kurulu(monkeypatch, tmp_path)
    monkeypatch.setattr(kur.shutil, "disk_usage", lambda _: SimpleNamespace(free=kur.KOPYA_PAYI))
    with pytest.raises(SystemExit, match="MB boş, kurulum"):
        kur.kur(arg)
    assert _ozet(arg.cikis) == once and not kur.kopya_yolu(arg.cikis).exists()


def test_boyut_siniri_son_dosyaya(monkeypatch, tmp_path):
    arg, once = _kurulu(monkeypatch, tmp_path)
    _sahte(monkeypatch, _hublar("h0", "h1", "h2", "h3"))
    monkeypatch.setattr(kur, "BOYUT_AZAMI", arg.cikis.stat().st_size - 1)
    assert "yerine konmadı" in kur.kur(arg)
    assert _ozet(arg.cikis) == once


def test_boyut_tahmini_dizinlemeyi_sayar(monkeypatch, tmp_path):
    with contextlib.closing(kur.ac(tmp_path / "d.db")) as b:
        dolu = b.execute("PRAGMA page_count").fetchone()[0] * 4096
        monkeypatch.setattr(kur, "BOYUT_AZAMI", int(dolu * (kur.TAHMIN - 0.1)))
        with pytest.raises(kur.ki.Durdu):
            kur.boyut_denetle(b)


def test_yarim_kopyalama_kopya_birakmaz_acilis_dizinleme_tablolarini_duser(monkeypatch, tmp_path):
    arg, once = _kurulu(monkeypatch, tmp_path)

    def yarim(kaynak, hedef):
        hedef.write_bytes(kaynak.read_bytes()[:4096])
        raise KeyboardInterrupt

    monkeypatch.setattr(kur.shutil, "copyfile", yarim)
    with pytest.raises(KeyboardInterrupt):
        kur.kur(arg)
    assert list(tmp_path.glob("dizin.db.*")) == [] and _ozet(arg.cikis) == once
    with contextlib.closing(kur.ac(arg.cikis)) as b:  # boyut tahmini yalnız satırları görür
        tablolar = {t for (t,) in b.execute("SELECT name FROM sqlite_master")}
    assert not {"ara", "arac", "sira", "hub_kume"} & tablolar


def _parcalar(monkeypatch, parcalar):
    """Sahte parça listesi: kayıt → parça anahtarları (her parça tek satır); `None`: liste
    alınamadı."""

    def listele(hub, _butce):
        anahtarlar = parcalar[hub["ad"]]
        if anahtarlar is None:
            raise kur.ki.Durdu("429")
        return [kur.ki.Parca(a, a, "https://h", lambda a=a: [_s("B", a, f"https://{a}.example")])
                for a in anahtarlar]  # fmt: skip

    monkeypatch.setattr(kur.ki, "parcalar", listele)
    monkeypatch.setattr(kur, "hublar", lambda *_: [{"ad": k, "bicim": "x", "lisans": ""}
                                                   for k in parcalar])  # fmt: skip


def _parcalari(yol):
    with contextlib.closing(sqlite3.connect(yol)) as b:
        return sorted(
            p for (p,) in b.execute("SELECT parca FROM bolum UNION SELECT parca FROM bitti")
        )


def test_secimden_dusen_ya_da_kayitta_olmayan_hubun_satirlari_silinir(monkeypatch, tmp_path):
    arg = _arg(tmp_path)
    _parcalar(monkeypatch, {"secim": ["l1", "l2", "l3"], "aile": ["a1"], "eski": ["e1"]})
    kur.kur(arg)
    _parcalar(monkeypatch, {"secim": ["l1", "l3", "l4"], "aile": None})  # eski: kayıttan çıktı
    notlar = kur.kur(arg)
    assert _parcalari(arg.cikis) == ["a1", "l1", "l3", "l4"]  # aile listelenemedi: dokunulmaz
    assert "secim: bayat 1 parça" in notlar and "kayıtta olmayan hub: bayat 1 parça" in notlar
    assert "4 hub" in notlar


@pytest.mark.parametrize("secim", [[], ["l1"]])
def test_bos_ya_da_cok_daralan_secim_eski_parcalari_silmez(monkeypatch, tmp_path, secim):
    """Boş ya da kesik cevap (`200 []`, değişen alan adı) seçimi boşaltır: bütün hub silinip
    atomik değişimle ürüne inmesin; eldeki parçalar kalır, not düşer."""
    arg = _arg(tmp_path)
    _parcalar(monkeypatch, {"secim": ["l1", "l2", "l3"]})
    kur.kur(arg)
    _parcalar(monkeypatch, {"secim": secim})
    notlar = kur.kur(arg)
    assert _parcalari(arg.cikis) == ["l1", "l2", "l3"]
    assert "secim: seçim boş ya da çok daraldı; eski parçalar silinmedi" in notlar


def test_kisisel_yildiz_dokumu_bagimsiz_liste_sayilmaz(tmp_path):
    """Genel kural (ad yazılmaz): depo adında stars/starred sözü ya da satırlarının çoğu "Awesome
    Stars" gibi bir kök başlık altında olan hub (`starred` aracının dökümü) "N listede"de sayılmaz;
    tek bir sorusu "Starred" geçen hub sayılır."""
    restic = "https://github.com/restic/restic"
    hublar = {
        "u/awesome-starred": [_s("Backup", "r", restic, "backup")],
        "v/awesome": [_s("Awesome Stars ![A](https://a) › Go", "r", restic, "backup"),
                      _s("Awesome Stars ![A](https://a) › C", "k", "https://github.com/k/k", "")],
        "w/awesome-backup": [_s("Awesome Backup › Tools", "r", restic, "backup")],
        "soru": [_s("Need backup", "r", restic, "backup"), _s("Backup", "b", "https://b.x", ""),
                 _s("Starred items manager", "s", "https://s.x", ""),
                 *(Satir(f"Starred q{i}", f"https://q.x/{i}", "q", f"https://q.x/{i}", "")
                   for i in range(3))],  # soru satırı araç değil: kuralda sayılmaz
    }  # fmt: skip
    yol = tmp_path / "d.db"
    with contextlib.closing(kur.ac(yol)) as b:
        for hub, satirlar in hublar.items():
            kd.yaz(b, hub, kd.Hub(hub, "https://h", "k", ""), satirlar)
        dz.dizinle(b, tmp_path / "katalog-yok.db")
    assert kd.aday_listesi("backup", yol=yol)[0]["listede"] == 2
