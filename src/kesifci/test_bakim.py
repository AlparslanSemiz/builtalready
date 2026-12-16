"""Komut yönlendirmesi, veri yolu çözümü (yeni, eski, ayar) ve kurulum planı."""

import os

from kesifci import yollar
from kesifci.__main__ import yonlendir
from kesifci.bakim import plan


def test_alt_komut_sinav_ve_arama_yonlendirilir():
    assert yonlendir(["kur", "--kuru"]) == ("kesifci.bakim", "kur", ["--kuru"])
    assert yonlendir(["sinav", "s.toml", "--ayrinti"])[2] == ["--sinav", "s.toml", "--ayrinti"]
    assert yonlendir(["markdown link checker", "--json"])[2] == ["markdown link checker", "--json"]
    assert yonlendir(["ara", "kur"]) == ("kesifci.once_var_mi", "main", ["kur"])


def test_eski_yer_kopyalanmadan_yeni_yer_once_kullanici_ayari_en_once(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.delenv("KESIF_KATALOG", raising=False)
    katalog = yollar.VERILER[0]
    assert yollar.coz(katalog) == ("yok", tmp_path / "kesifci/katalog/katalog.db")
    eski = tmp_path / "lonca/katalog/katalog.db"
    eski.parent.mkdir(parents=True)
    eski.write_bytes(b"x")
    assert yollar.coz(katalog) == ("eski", eski)
    yollar.ayarla()
    assert os.environ["KESIF_KATALOG"] == str(eski)
    monkeypatch.delenv("KESIF_KATALOG")
    yeni = tmp_path / "kesifci/katalog/katalog.db"
    yeni.parent.mkdir(parents=True)
    yeni.write_bytes(b"x")
    assert yollar.coz(katalog) == ("yeni", yeni)
    monkeypatch.setenv("KESIF_KATALOG", "/baska.db")
    assert yollar.coz(katalog)[0] == "ayar"


def test_kur_plani_var_olani_atlar_artimlilari_her_zaman_kosar():
    assert plan(False, False, lambda _: True) == ["taze", "kaynak-dizini"]
    assert plan(False, True, lambda _: False) == [
        "katalog",
        "taze",
        "kaynak-dizini",
        "ihtiyac",
        "gomme",
    ]
    assert plan(True, False, lambda _: True) == ["katalog", "taze", "kaynak-dizini", "ihtiyac"]
