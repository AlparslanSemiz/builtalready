"""Keşifçi disk önbelleği (`onbellek.oku`/`yaz`/`bakim`; Homebrew, model ve GitHub aynı yoldan):
disk hatası koşuyu düşürmez, bozuk kayıt silinip yeniden indirilir, gelecekteki tarih bayattır,
JSON olmayan ve eksik bildirilen arama cevabı önbelleğe girmez, açılışta süresi dolan ve yarım
kayıt silinir, tavan tutulur; GitHub önbelleğinin anahtarı yol ve parametre, `TAZELIK`'ten eski
kayıt ağdan, bağ izlenmez, hata saklanmaz."""

import json
import os
import threading
import time

import pytest

from omurga.kesif import _dis, onbellek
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

    monkeypatch.setattr(_dis, "github", github)
    return cagri


def test_json_olmayan_cevap_onbellege_girmez(monkeypatch, tmp_path):
    cagri = _sahte_github(monkeypatch, '{"items": [')
    with onbellek.acik(tmp_path / "gh"):
        onbellek.github("search/repositories", {"q": "x"})
        onbellek.github("search/repositories", {"q": "x"})
    assert len(cagri) == 2 and not list((tmp_path / "gh").glob("*.txt"))


def test_eksik_bildirilen_arama_onbellege_girmez_eski_kaydi_silinir(monkeypatch, tmp_path):
    """`incomplete_results: true` (GitHub aramayı bitiremedi) diske yazılmaz; daha önce yazılmış
    eksik kayıt ıskadır ve silinir: sınavın yeniden denemesi ağa gider (X8)."""
    eksik = '{"incomplete_results": true, "items": []}'
    cagri = _sahte_github(monkeypatch, eksik)
    with onbellek.acik(tmp_path / "gh") as sayac:
        onbellek.github("search/repositories", {"q": "x"})
        onbellek.github("search/repositories", {"q": "x"})
    assert len(cagri) == 2 and sayac["disk"] == 0 and not list((tmp_path / "gh").glob("*.txt"))
    _sahte_github(monkeypatch, '{"incomplete_results": false, "items": []}')
    with onbellek.acik(tmp_path / "gh"):
        onbellek.github("search/repositories", {"q": "x"})
    (kayit,) = (tmp_path / "gh").glob("*.txt")
    kayit.write_text(eksik, encoding="utf-8")  # eski sürümün yazdığı eksik kayıt
    with onbellek.acik(tmp_path / "gh") as sayac:
        onbellek.github("search/repositories", {"q": "x"})
    assert sayac == {"disk": 0, "ag": 1, "yazilamadi": 0} and "false" in kayit.read_text()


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


def test_github_onbellegi_bagi_izlemez_hatayi_saklamaz(tmp_path, monkeypatch):
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append(yol)
        if yol == "kopuk":
            raise Taranamadi("ağ yok")
        return json.dumps([yol, parametre, ham])

    monkeypatch.setattr(_dis, "github", github)
    with onbellek.acik(tmp_path / "gh") as sayac:
        assert (
            onbellek.github("a", {"q": 1})
            == onbellek.github("a", {"q": 1})
            == json.dumps(["a", {"q": 1}, False])
        )
        for _ in range(2):
            with pytest.raises(Taranamadi):
                onbellek.github("kopuk")
        (kayit,) = (tmp_path / "gh").iterdir()
        (sahte := tmp_path / "sahte").write_text('"SAHTE"', encoding="utf-8")
        kayit.unlink()
        kayit.symlink_to(sahte)
        assert onbellek.github("a", {"q": 1}) != '"SAHTE"'
    assert cagri == ["a", "kopuk", "kopuk", "a"] and sayac["disk"] == 1
    (tmp_path / "dosya").write_text("", encoding="utf-8")
    with onbellek.acik(tmp_path / "dosya" / "alt") as sayac:  # dizin açılamaz: ölümcül değil
        assert onbellek.github("b") == json.dumps(["b", None, False])
        assert sayac["yazilamadi"] == 1
    onbellek.github("a", {"q": 1})  # blok dışında önbellek kapalı: yine ağa gider
    assert cagri[-1] == "a" and len(cagri) == 6


def test_github_onbellegi_parametreye_gore_ayri_bayat_kayit_agdan(tmp_path, monkeypatch):
    """Aynı yol, farklı sorgu iki ayrı kayıt; `TAZELIK`'ten eski kayıt ağdan tazelenir, daha
    yenisi diskten gelir."""
    monkeypatch.setattr(
        _dis, "github", lambda yol, parametre=None, ham=False: json.dumps(parametre)
    )
    with onbellek.acik(tmp_path / "gh") as sayac:
        assert onbellek.github("ara", {"q": 1}) != onbellek.github("ara", {"q": 2})
        assert sayac["ag"] == 2 and len(list((tmp_path / "gh").iterdir())) == 2
        kayit = next((tmp_path / "gh").iterdir())
        for yas, kaynak in ((onbellek.TAZELIK - 86400, "disk"), (onbellek.TAZELIK + 86400, "ag")):
            zaman = time.time() - yas
            os.utime(kayit, (zaman, zaman))
            once = sayac[kaynak]
            for q in (1, 2):  # biri eskitilen kayıt
                onbellek.github("ara", {"q": q})
            assert sayac[kaynak] > once, kaynak


def test_kosu_bellegi_ic_ice_ve_eszamanli_cikista_kapanir():
    """A gir, B gir, A çık (bellek B için açık), B çık (kapalı); iç içe blok da aynı belleği
    paylaşır (C4: eskiden B çıkınca bellek süresiz açık kalıyordu)."""
    cagri = []

    def getir():
        cagri.append(1)
        return "x"

    a, b = onbellek.kosu(), onbellek.kosu()
    a.__enter__()
    b.__enter__()
    with onbellek.kosu():
        onbellek.bir_kez("k", getir)
    a.__exit__(None, None, None)
    onbellek.bir_kez("k", getir)
    assert len(cagri) == 1  # B açık: bellek sürüyor
    b.__exit__(None, None, None)
    onbellek.bir_kez("k", getir)
    onbellek.bir_kez("k", getir)
    assert len(cagri) == 3 and onbellek.KOSU.bellek is None


def test_tavan_yazarken_de_korunur_tarama_yalniz_asimda(tmp_path, monkeypatch):
    """Açık önbelleğe yazılan cevaplar tavanı aşmaz (C13: eskiden yalnız açılışta budanıyordu);
    dizin her yazmada değil yalnız bütçe aşılınca taranır."""
    monkeypatch.setattr(
        _dis, "github", lambda yol, parametre=None, ham=False: json.dumps("a" * 990)
    )
    monkeypatch.setattr(onbellek, "DISK_AZAMI", 10_000)
    taranan, asil = [], onbellek.bakim
    monkeypatch.setattr(onbellek, "bakim", lambda *a: taranan.append(1) or asil(*a))
    with onbellek.acik(tmp_path / "gh"):
        for i in range(60):
            onbellek.github(f"repos/o/r{i}")
            toplam = sum(p.stat().st_size for p in (tmp_path / "gh").iterdir())
            assert toplam <= onbellek.DISK_AZAMI, i
    assert 1 < len(taranan) <= 60 // 2


def test_budama_bekleyen_yazmanin_ayirmasini_kaybetmez(tmp_path, monkeypatch):
    """A yerini ayırdı, henüz yazmadı; B'nin ayırması budamayı tetikler: A'nın ayırması
    kaybolmaz, diskteki toplam tavanı aşmaz (X6: eskiden 110 bayt / 100 tavan)."""
    boyut = {"repos/o/a": 60, "repos/o/b": 50}
    monkeypatch.setattr(_dis, "github", lambda yol, *_a, **_k: json.dumps("a" * (boyut[yol] - 2)))
    monkeypatch.setattr(onbellek, "DISK_AZAMI", 100)
    asil, a_yaziyor, b_bitti = onbellek.yaz, threading.Event(), threading.Event()

    def yaz(yol, metin):
        if len(metin) == 60:  # A: B'yi bekler (kilit B'yi tutuyorsa süre dolar)
            a_yaziyor.set()
            b_bitti.wait(0.5)
        return asil(yol, metin)

    monkeypatch.setattr(onbellek, "yaz", yaz)
    with onbellek.acik(tmp_path / "gh"):
        a = threading.Thread(target=onbellek.github, args=("repos/o/a",))
        a.start()
        a_yaziyor.wait(2)
        b = threading.Thread(target=lambda: onbellek.github("repos/o/b") and b_bitti.set())
        b.start()
        a.join(5)
        b.join(5)
    toplam = sum(p.stat().st_size for p in (tmp_path / "gh").iterdir())
    assert toplam <= onbellek.DISK_AZAMI


def test_yarim_yazma_model_ve_kok_dizinde_de_silinir_okunurken_silinen_iska(tmp_path):
    simdi = time.time()
    for alt in ("model", "kok"):
        (tmp_path / alt).mkdir()
        for ad, yas in ((".yaz-eski.tmp", onbellek.YARIM_YAS + 10), (".yaz-suren.tmp", 0)):
            (tmp_path / alt / ad).write_text("x", encoding="utf-8")
            os.utime(tmp_path / alt / ad, (simdi - yas, simdi - yas))
    onbellek.yaz(tmp_path / "model" / "k.json", "{}")  # yazma
    assert onbellek.oku(tmp_path / "kok" / "yok.json", None) is None  # okuma
    for alt in ("model", "kok"):
        assert not (tmp_path / alt / ".yaz-eski.tmp").exists(), alt
        assert (tmp_path / alt / ".yaz-suren.tmp").exists(), alt  # başka koşu yazıyor


def test_okunurken_silinen_kayit_iska_yerine_geleni_silmez(tmp_path, monkeypatch):
    """Budama ya da başka koşu kaydı `lstat` ile açma arasında silerse ıska; araya giren yeni
    kayıt silinmez."""
    yol = tmp_path / "k.json"
    yol.write_text("{}", encoding="utf-8")
    asil = os.open

    def acarken_silinir(ad, *a, **k):
        if ad == yol:
            raise FileNotFoundError(ad)
        return asil(ad, *a, **k)

    monkeypatch.setattr(onbellek.os, "open", acarken_silinir)
    assert onbellek.oku(yol, None) is None and yol.exists()
