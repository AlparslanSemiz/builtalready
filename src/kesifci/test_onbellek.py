"""Keşifçi disk önbelleği (`onbellek.oku`/`yaz`/`bakim`; Homebrew, model ve GitHub aynı yoldan):
disk hatası koşuyu düşürmez, bozuk kayıt silinip yeniden indirilir, gelecekteki tarih bayattır,
JSON olmayan cevap önbelleğe girmez, açılışta süresi dolan ve yarım kayıt silinir, tavan tutulur."""

import os
import threading
import time

import pytest

from omurga.kesif import onbellek
from omurga.kesif import paketler as kp
from omurga.kesif._dis import Taranamadi

KAYIT = [["tmux", "Terminal multiplexer", "tmux/tmux", 5, "formula"]]


def ag_yok():
    raise Taranamadi("ağ yok")


@pytest.fixture(name="dizin")
def _dizin(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache" / "lonca-kesifci"


def test_yazilamayan_dizin_kosuyu_dusurmez_not_doner(dizin):
    dizin.mkdir(parents=True)
    dizin.chmod(0o500)
    try:
        assert kp.onbellekli("brew", lambda: KAYIT) == (
            KAYIT,
            "önbellek yazılamadı (PermissionError)",
        )
    finally:
        dizin.chmod(0o700)


def test_dizin_olan_kayit_iskadir_yazma_notu_doner(dizin):
    (dizin / "brew.json").mkdir(parents=True)
    kayitlar, not_ = kp.onbellekli("brew", lambda: KAYIT)
    assert kayitlar == KAYIT and not_ and "yazılamadı" in not_


def test_utf8_olmayan_taze_kayit_silinir_yeniden_indirilir(dizin):
    dizin.mkdir(parents=True)
    (dizin / "brew.json").write_bytes(b"\xff\xfe[]")
    with pytest.raises(Taranamadi):
        kp.onbellekli("brew", ag_yok)
    assert not (dizin / "brew.json").exists()  # bozuk kayıt silindi
    assert kp.onbellekli("brew", lambda: KAYIT) == (KAYIT, None)
    assert kp.onbellekli("brew", ag_yok) == (KAYIT, None)


def test_gelecek_tarihli_kayit_bayattir(dizin):
    assert kp.onbellekli("brew", lambda: KAYIT) == (KAYIT, None)
    gelecek = time.time() + 10 * 365 * kp.GUN
    os.utime(dizin / "brew.json", (gelecek, gelecek))
    assert onbellek.oku(dizin / "brew.json", None) is None
    assert kp.onbellekli("brew", lambda: [["yeni"]]) == ([["yeni"]], None)  # indirildi


def test_eszamanli_yazmalar_yarim_dosya_birakmaz(dizin):
    hatalar: list[Exception] = []

    def yaz(n):
        try:
            for _ in range(30):
                kp.onbellekli(f"ortak{n % 2}", lambda: KAYIT * 50)
                os.utime(dizin / f"ortak{n % 2}.json", (0, 0))  # bir sonraki tur yine yazsın
        except (OSError, ValueError, Taranamadi) as hata:  # iş parçacığı hatası kaybolmasın
            hatalar.append(hata)

    isler = [threading.Thread(target=yaz, args=(n,)) for n in range(4)]
    for i in isler:
        i.start()
    for i in isler:
        i.join()
    assert hatalar == [] and not list(dizin.glob(".yaz-*"))
    assert dizin.stat().st_mode & 0o777 == 0o700


def _sahte_github(monkeypatch, cevap):
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append(yol)
        return cevap

    monkeypatch.setattr(onbellek._dis, "github", github)
    return cagri


def test_json_olmayan_cevap_onbellege_girmez(monkeypatch, tmp_path):
    cagri = _sahte_github(monkeypatch, '{"items": [')
    with onbellek.acik(tmp_path / "gh"):
        onbellek.github("search/repositories", {"q": "x"})
        onbellek.github("search/repositories", {"q": "x"})
    assert len(cagri) == 2 and not list((tmp_path / "gh").glob("*.txt"))


def test_bozuk_disk_kaydi_silinir_agdan_okunur(monkeypatch, tmp_path):
    cagri = _sahte_github(monkeypatch, '{"items": []}')
    with onbellek.acik(tmp_path / "gh"):
        onbellek.github("repos/o/r")
    (kayit,) = (tmp_path / "gh").glob("*.txt")
    kayit.write_text('{"items": [', encoding="utf-8")  # kesik gövde
    with onbellek.acik(tmp_path / "gh") as sayac:
        assert onbellek.github("repos/o/r") == '{"items": []}'
    assert len(cagri) == 2 and sayac["ag"] == 1 and kayit.read_text() == '{"items": []}'


def test_acilista_eski_yarim_ve_tavani_asan_kayit_silinir(tmp_path, monkeypatch):
    dizin, simdi = tmp_path / "gh", time.time()
    dizin.mkdir()
    dosyalar = {
        "eski.txt": simdi - onbellek.TAZELIK - 10,
        "gelecek.txt": simdi + 3600,
        ".yaz-yarim.tmp": simdi - onbellek.YARIM_YAS - 10,
        ".yaz-suren.tmp": simdi,  # başka koşu şu an yazıyor: dokunulmaz
        "a.txt": simdi - 300,
        "b.txt": simdi - 200,
        "c.txt": simdi - 100,
    }
    for ad, zaman in dosyalar.items():
        (dizin / ad).write_text("x" * 10, encoding="utf-8")
        os.utime(dizin / ad, (zaman, zaman))
    monkeypatch.setattr(onbellek, "DISK_AZAMI", 25)  # üç kayıt 30 bayt: en eskisi gider
    with onbellek.acik(dizin):
        pass
    assert sorted(p.name for p in dizin.iterdir()) == [".yaz-suren.tmp", "b.txt", "c.txt"]
