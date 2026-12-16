"""Kaynak dizini: kurucu küçük dosya kurar (katalog yıldızı, kopya liste kümesi tek sayılır), aday
listesi katalog dışını ve GitHub dışını tutar, maden haritası bölümleri, komşular dar bölümden
gelir; kanal yalnız ortam anahtarıyla açılır, dosya yoksa `Uygulanamaz`."""

import argparse
import contextlib
import sqlite3

import pytest

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_kur as kur
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Uygulanamaz
from omurga.kesif.kaynak_okur import Satir


def _s(bolum: str, ad: str, adres: str, aciklama: str = "") -> Satir:
    return Satir(bolum, f"https://h.example#{bolum}", ad, adres, aciklama)


ORTAK = [_s("Misc", f"t{i}", f"https://github.com/o/t{i}", "misc tool") for i in range(45)]
HUBLAR = {  # hub → satırlar; "kopya" "liste-a"nın %100 kopyası (≥ 30 araç): tek sayılmalı
    "liste-a": [*ORTAK, _s("Backup", "restic", "https://github.com/restic/restic", "fast backup"),
                _s("Backup", "borg", "https://borgbackup.org", "dedup backup")],
    "kopya": [*ORTAK, _s("Backup", "restic", "https://github.com/restic/restic", "backup")],
    "liste-b": [_s("Backup tools", "restic", "https://github.com/restic/restic", "backup"),
                _s("Backup tools", "kopia", "https://github.com/kopia/kopia", "backup sync"),
                _s("Backup tools", "borg", "https://www.borgbackup.org/", "backup")],
    "buyuk": [*(_s("Her sey", f"m{i}", f"https://m{i}.example", "misc") for i in range(96)),
              *(_s("Her sey", f"y{i}", f"https://y{i}.example", "backup") for i in range(4))],
    "soru": [Satir("Need backup", "https://q.example/1", "Need backup", "https://q.example/1",
                   "backup question")],
}  # fmt: skip


@pytest.fixture
def dizin(tmp_path):
    """Küçük katalog (yalnız restic) ve kurucuyla dizin dosyası."""
    katalog = tmp_path / "katalog.db"
    with contextlib.closing(sqlite3.connect(katalog)) as k:
        k.execute("CREATE TABLE repo(ad TEXT, yildiz INT)")
        k.execute("INSERT INTO repo VALUES ('restic/restic', 30000)")
        k.commit()
    yol = tmp_path / "dizin.db"
    with contextlib.closing(kur.ac(yol)) as b:
        for hub, satirlar in HUBLAR.items():
            kd.yaz(b, hub, kd.Hub(hub, f"https://{hub}.example", "kayit", "CC-BY-SA-4.0"), satirlar)
        ozet = kur.dizinle(b, katalog)
    assert "(1 kopya kümesi)" in ozet
    return yol


def test_aday_listesi_katalog_disi_github_disi_ve_bagimsiz_hub(dizin):
    adaylar = kd.aday_listesi("backup", yol=dizin)
    adlar = [a["ad"] for a in adaylar]
    assert adlar[0] == "restic/restic" and {"kopia/kopia", "borg"} <= set(adlar)
    restic = adaylar[0]
    assert restic["katalogda"] and restic["hub_sayisi"] == 2  # liste-a ve kopyası tek
    kopia = next(a for a in adaylar if a["ad"] == "kopia/kopia")
    assert not kopia["katalogda"] and "katalogda yok" in kopia["kaynak"][0]
    assert (
        "CC-BY-SA-4.0" in kopia["kaynak"][0] and kopia["link"] == "https://github.com/kopia/kopia"
    )
    borg = next(a for a in adaylar if a["ad"] == "borg")
    assert borg["link"] == "https://borgbackup.org" and borg["hub_sayisi"] == 2  # www. aynı araç
    assert "Need backup" not in adlar  # soru maden adresidir, aday değil
    assert kd.aday_listesi("zzzyok", yol=dizin) == []


def test_maden_haritasi_yogun_bolum_once_kopya_bir_kez(dizin):
    harita = kd.maden_haritasi("backup", ilk=3, yol=dizin)
    adlar = [h["ad"] for h in harita]
    assert len(harita) == 3 and "buyuk › Her sey" not in adlar  # 4/100 eşleşen dev bölüm geride
    assert sum(a.endswith("› Backup") for a in adlar) == 1  # liste-a ve kopyası bir kez
    b = next(h for h in harita if h["ad"] == "liste-b › Backup tools")
    assert b["adres"] == "https://h.example#Backup tools" and b["eslesen"] == 3
    hepsi = {h["ad"] for h in kd.maden_haritasi("backup", ilk=10, yol=dizin)}
    assert {"soru › Need backup", "buyuk › Her sey"} <= hepsi


def test_komsular_dar_bolumden_birlikte_gecis_sayisiyla(dizin):
    komsu = kd.komsular("https://github.com/restic/restic", yol=dizin)
    assert komsu[0] == {"ad": "borg", "adres": "https://borgbackup.org", "bolum_sayisi": 2}
    assert {k["ad"] for k in komsu} == {"borg", "kopia/kopia"}  # 45 araçlı Misc dar değil
    assert kd.komsular("o/t1", yol=dizin) == []  # yalnız geniş bölümde


def test_kanal_ortam_anahtariyla_acilir(monkeypatch, dizin):
    monkeypatch.delenv("LONCA_KAYNAK_DIZINI", raising=False)
    assert kd.kanal() == []
    monkeypatch.setenv("LONCA_KAYNAK_DIZINI", "1")
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    assert [k["tarama"] for k in kd.kanal()] == ["kaynak-dizini"]
    adaylar = ovm.kaynak_tara(kd.kanal()[0], "backup", {})
    assert adaylar[0]["ad"] == "restic/restic" and len(adaylar) <= kd.KANAL_AZAMI


def test_dosya_yoksa_ya_da_kuruluyorsa_uygulanamaz(tmp_path, dizin):
    with pytest.raises(Uygulanamaz, match="yok"):
        kd.aday_listesi("backup", yol=tmp_path / "yok.db")
    kur.ac(dizin).close()  # yazmaya açılınca FTS düşer: sorgu "kuruluyor"
    with pytest.raises(Uygulanamaz, match="kuruluyor"):
        kd.maden_haritasi("backup", yol=dizin)


def test_kopya_kumeleri_birlesim():
    kumeler = kur.kopya_kumeleri([("b", "c"), ("a", "b"), ("x", "y")])
    assert kumeler == {"a": "a", "b": "a", "c": "a", "x": "x", "y": "x"}


def test_yaz_ayni_parcayi_yerinde_tazeler(tmp_path):
    yol = tmp_path / "d.db"
    with contextlib.closing(kur.ac(yol)) as b:
        hub = kd.Hub("h", "https://h", "k", "")
        kd.yaz(b, "p", hub, [_s("B", "eski", "https://e.example")])
        kd.yaz(b, "p", hub, [_s("B", "yeni", "https://y.example")])
        assert [r[0] for r in b.execute("SELECT ad FROM satir")] == ["yeni"]
        b.execute("UPDATE satir SET anahtar = 'eski-kural'")
        kur.dizinle(b, tmp_path / "katalog-yok.db")  # katalogsuz da kurulur
        assert b.execute("SELECT anahtar FROM satir").fetchone()[0] == "y.example"  # yeniden
    assert kd.aday_listesi("yeni", yol=yol)[0]["katalogda"] is False


def test_hub_kaydi_gecerli():
    hublar = kur.hublar()
    assert {h["bicim"] for h in hublar} >= {"awesome-secim", "markdown", "yigin", "cncf"}
    for h in kur.KAYIT.read_text().split("[[hub]]")[1:]:  # her kayıt tam
        assert all(f"\n{alan} = " in h for alan in ("ad", "adres", "bicim", "lisans", "durum"))
    with pytest.raises(SystemExit):
        kur.hublar(["yok-boyle-hub"])


def test_bir_hubun_durmasi_otekileri_durdurmaz(monkeypatch, tmp_path):
    def dur(*_):
        raise kur.ki.Durdu("429")

    monkeypatch.setattr(kur, "topla", dur)
    arg = argparse.Namespace(cikis=tmp_path / "d.db", yigin=0)
    notlar = kur._hub_topla(
        sqlite3.connect(":memory:"), {"ad": "h", "bicim": "x"}, kur.ki.Butce(0), arg
    )
    assert notlar[0].startswith("h: durdu")


def test_tara_kanali_yalniz_anahtarla_katar(monkeypatch, bos_ag, dizin, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "katalog-yok.db"))
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    monkeypatch.delenv("LONCA_KAYNAK_DIZINI", raising=False)
    kapali = ovm.tara("backup")
    assert "kaynak-dizini" not in kapali["bakilan_kaynaklar"]
    monkeypatch.setenv("LONCA_KAYNAK_DIZINI", "1")
    acik = ovm.tara("backup")
    assert "kaynak-dizini" in acik["bakilan_kaynaklar"]
    assert "restic/restic" in [a["ad"] for a in acik["adaylar"]]
