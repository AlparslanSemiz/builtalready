"""Kaynak dizini: kurucu küçük dosya kurar (katalog yıldızı, kopya liste kümesi tek sayılır), aday
listesi katalog dışını ve GitHub dışını tutar, maden haritası bölümleri, komşular dar bölümden
gelir; ürüne yuva kipiyle katılır (ilk 3 değişmez, canlı doğrulama, "N listede"), dosya yoksa
ya da anahtar kapalıysa sonuç dizinsizle aynı."""

import argparse
import contextlib
import json
import re
import sqlite3

import pytest

from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import kaynak_kur as kur
from omurga.kesif import once_var_mi as ovm
from omurga.kesif import web
from omurga.kesif._dis import Taranamadi, Uygulanamaz, ag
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
    "sahte": [Satir("Backup", "https://baska.example/#b", "x", "https://baska.example/#b",
                    "backup")],
}  # fmt: skip
HUB_ADRESI = {"soru": "https://q.example", "sahte": "https://h.example"}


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
            adres = HUB_ADRESI.get(hub, "https://h.example")
            kd.yaz(b, hub, kd.Hub(hub, adres, "kayit", "CC-BY-SA-4.0"), satirlar)
        ozet = kur.dizinle(b, katalog)
    assert "(1 kopya kümesi)" in ozet
    return yol


def test_aday_listesi_katalog_disi_github_disi_ve_bagimsiz_hub(dizin):
    adaylar = kd.aday_listesi("backup", yol=dizin)
    adlar = [a["ad"] for a in adaylar]
    assert adlar[0] == "restic/restic" and {"kopia/kopia", "borg"} <= set(adlar)
    restic = adaylar[0]
    assert restic["katalogda"] and restic["listede"] == 2  # liste-a ve kopyası tek
    assert "2 listede" in restic["kaynak"][0]
    kopia = next(a for a in adaylar if a["ad"] == "kopia/kopia")
    assert not kopia["katalogda"] and "katalogda yok" in kopia["kaynak"][0]
    assert (
        "CC-BY-SA-4.0" in kopia["kaynak"][0] and kopia["link"] == "https://github.com/kopia/kopia"
    )
    borg = next(a for a in adaylar if a["ad"] == "borg")
    assert borg["link"] == "https://borgbackup.org" and borg["listede"] == 2  # www. aynı araç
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
    assert "sahte › Backup" not in hepsi  # bölüm adresi hub'ın adresiyle başlamıyor


def test_komsular_dar_bolumden_birlikte_gecis_sayisiyla(dizin):
    komsu = kd.komsular("https://github.com/restic/restic", yol=dizin)
    assert komsu[0] == {
        "ad": "borg",
        "adres": "https://borgbackup.org",
        "bolum_sayisi": 2,
        "depo": None,
    }
    assert {k["ad"] for k in komsu} == {"borg", "kopia/kopia"}  # 45 araçlı Misc dar değil
    assert kd.komsular("o/t1", yol=dizin) == []  # yalnız geniş bölümde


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
    fmhy = re.compile(next(h for h in hublar if h["ad"] == "fmhy")["dislanan"])
    assert fmhy.search("AI Tools › AI Prompts / Jailbreaking")
    assert not fmhy.search("AI Tools › AI Chatbots")


def test_bir_hubun_durmasi_otekileri_durdurmaz(monkeypatch, tmp_path):
    def dur(*_):
        raise kur.ki.Durdu("429")

    monkeypatch.setattr(kur, "topla", dur)
    arg = argparse.Namespace(cikis=tmp_path / "d.db", yigin=0, tazele=False)
    notlar = kur._hub_topla(
        sqlite3.connect(":memory:"), {"ad": "h", "bicim": "x"}, kur.ki.Butce(0), arg
    )
    assert notlar[0].startswith("h: durdu")


def _github(monkeypatch, arsivli=(), yok=(), hata=()):
    """Sahte GitHub repo ucu: `yok` 404, `hata` 502, öteki depolar 10 yıldızla (`arsivli`
    arşivli)."""

    def oku(yol, *_, **__):
        depo = yol.removeprefix("repos/")
        if depo in yok or depo in hata:
            raise Taranamadi("gh", None, ag.Http(404 if depo in yok else 502))
        return json.dumps({"full_name": depo, "stargazers_count": 10, "archived": depo in arsivli})

    monkeypatch.setattr(kd.zg.kk, "gh_oku", oku)


def _sonuc(n):
    adaylar = [
        {"ad": f"o/a{i}", "link": f"https://github.com/o/a{i}", "kaynak": ["x"]} for i in range(n)
    ]
    return {"adaylar": adaylar, "taranamadi": {}, "bakilan_kaynaklar": []}


@pytest.mark.parametrize("uzunluk", [12, 5, 0])
def test_yuva_ilk_ucu_degistirmez_son_yerlere_dogrulanmisi_koyar(monkeypatch, dizin, uzunluk):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch, arsivli={"restic/restic"}, yok={"kopia/kopia"})
    sonuc = _sonuc(uzunluk)
    once = [a["ad"] for a in sonuc["adaylar"]]
    kd.yuvala(sonuc, "backup")
    adlar = [a["ad"] for a in sonuc["adaylar"]]
    yer = min(uzunluk, kd.ILK - kd.YUVA)
    assert adlar[:yer] == once[:yer] and adlar[yer + 2 :] == once[yer:]  # öndekiler yerinde
    assert adlar[yer : yer + 2] == ["restic/restic", "borg"]  # kopia 404: düştü, sıradaki geldi
    restic, borg = sonuc["adaylar"][yer : yer + 2]
    assert restic["arsiv"] and restic["yildiz"] == 10 and "doğrulanmadı" not in restic["kaynak"]
    assert borg["kaynak"][-1] == "doğrulanmadı" and borg["listede"] == 2  # GitHub dışı
    assert sonuc["bulunamayan"] == ["kopia/kopia"] and "kaynak-dizini" in sonuc["bakilan_kaynaklar"]


def test_yuva_kapali_ya_da_dosya_yoksa_hicbir_sey_yapmaz(monkeypatch, dizin, tmp_path):
    _github(monkeypatch)
    for anahtar, dosya in (("0", dizin), ("", tmp_path / "yok.db")):
        monkeypatch.setenv("LONCA_KAYNAK_DIZINI", anahtar)
        monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dosya))
        sonuc = _sonuc(3)
        kd.yuvala(sonuc, "backup")
        kd.komsu_ekle(sonuc)
        assert sonuc == _sonuc(3)


def test_yuva_dosya_bozuksa_not_duser_liste_ayni(monkeypatch, dizin):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    kur.ac(dizin).close()  # FTS düştü: "kuruluyor"
    sonuc = _sonuc(3)
    kd.yuvala(sonuc, "backup")
    assert sonuc["adaylar"] == _sonuc(3)["adaylar"] and "kaynak-dizini" in sonuc["uygulanamaz"]


def test_liste_sayisi_her_adaya(dizin):
    adaylar = [
        {"ad": "Restic/Restic", "link": "x"},
        {"ad": "borg", "link": "https://www.borgbackup.org/"},
        {"ad": "yok/yok", "link": "y"},
    ]
    kd.liste_sayilari(adaylar, dizin)
    assert [a.get("listede") for a in adaylar] == [2, 2, None]


def test_komsu_ekle_yalniz_dogrulanan_github_komsusu_havuza(monkeypatch, dizin):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "restic/restic", "link": "https://github.com/restic/restic"}]
    kd.komsu_ekle(sonuc)
    assert sonuc["dizin_komsu"] == ["kopia/kopia"]  # borg GitHub dışı: komşu olmaz
    assert sonuc["adaylar"][-1]["kaynak"] == ["dizin komşusu: restic/restic"]
    for kotu in ({"yok": {"kopia/kopia"}}, {"hata": {"kopia/kopia"}}):  # 404 ya da okunamadı
        _github(monkeypatch, **kotu)
        sonuc["adaylar"] = sonuc["adaylar"][:1]
        kd.komsu_ekle(sonuc)
        assert sonuc["dizin_komsu"] == [] and len(sonuc["adaylar"]) == 1


def test_tara_dizini_yuvayla_katar_ilk_uc_ayni(monkeypatch, bos_ag, dizin, tmp_path):
    monkeypatch.setenv("LONCA_KATALOG", str(tmp_path / "katalog-yok.db"))
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)
    acik = ovm.tara("backup")
    assert "kaynak-dizini" in acik["bakilan_kaynaklar"]
    assert [a["ad"] for a in acik["adaylar"]][:2] == ["restic/restic", "borg"]
    monkeypatch.setenv("LONCA_KAYNAK_DIZINI", "0")
    assert "kaynak-dizini" not in ovm.tara("backup")["bakilan_kaynaklar"]


def test_tara_komsulari_yalniz_hakemli_ya_da_derin_kosuda_ekler(monkeypatch, bos_ag):
    cagri = []
    monkeypatch.setattr(ovm.kucuk.kd, "komsu_ekle", lambda s: cagri.append(s["aranan"]))
    monkeypatch.setattr(ovm.web, "ekle", lambda *_: None)
    ovm.tara("backup")
    assert cagri == []
    ovm.tara("backup", model=ovm.km.Hazir(derin=True))
    assert cagri == ["backup"]


def test_en_iyi_satir_cok_listede_zayif_geceni_gecer(tmp_path):
    yol = tmp_path / "d.db"
    with contextlib.closing(kur.ac(yol)) as b:
        for i in range(6):  # ünlü araç altı listede, açıklamasında uzak bir "backup" sözüyle
            uzun = "misc tool for many things and also " * 6 + "backup"
            satir = _s(f"Genel {i}", "unlu", "https://github.com/o/unlu", uzun)
            kd.yaz(b, f"h{i}", kd.Hub(f"h{i}", "https://h", "k", ""), [satir])
        dar = [_s("Backup", "yedek", "https://github.com/o/yedek", "backup tool")]
        kd.yaz(b, "dar", kd.Hub("dar", "https://d", "k", ""), dar)
        kur.dizinle(b, tmp_path / "katalog-yok.db")
    assert [a["ad"] for a in kd.aday_listesi("backup", yol=yol)] == ["o/yedek", "o/unlu"]


def test_yuva_listedeki_adaya_liste_sayisi_yazar(monkeypatch, dizin):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    _github(monkeypatch)
    sonuc = _sonuc(0)
    sonuc["adaylar"] = [{"ad": "restic/restic", "link": "https://github.com/restic/restic"}]
    kd.yuvala(sonuc, "backup")
    assert sonuc["adaylar"][0]["listede"] == 2 and sonuc["adaylar"][0]["ad"] == "restic/restic"


def test_bolum_adi_aracin_kendi_sozunden_hafif(tmp_path):
    yol = tmp_path / "d.db"
    with contextlib.closing(kur.ac(yol)) as b:
        satirlar = [_s("Backup", "aaa", "https://a.example", "file sync tool"),
                    _s("Misc", "bbb", "https://b.example", "backup sync tool")]  # fmt: skip
        kd.yaz(b, "h", kd.Hub("h", "https://h", "k", ""), satirlar)
        kur.dizinle(b, tmp_path / "katalog-yok.db")
    assert [a["ad"] for a in kd.aday_listesi("backup", yol=yol)] == ["bbb", "aaa"]


def test_web_istemine_maden_haritasi_yalniz_anahtarla(monkeypatch, dizin, tmp_path):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    duz = web.ISTEM.format(ihtiyac="backup")
    assert web.istem("backup") == duz  # varsayılan kapalı: ölçülen istem
    monkeypatch.setenv(web.HARITA, "1")
    metin = web.istem("backup")
    adresler = [s.removeprefix("- ") for s in metin.split(web.HARITA_METNI)[1].splitlines()]
    assert metin.startswith(duz) and 0 < len(adresler) <= web.HARITA_AZAMI
    monkeypatch.setattr(web, "HARITA_AZAMI", 2)
    assert len(web.istem("backup").split(web.HARITA_METNI)[1].splitlines()) == 2
    assert all(a.startswith(("https://h.example#", "https://q.example")) for a in adresler)
    assert web.HARITA_METNI in web.istem("backup", {"is": "Back up files."})
    assert web.istem("zzzyok") == web.ISTEM.format(ihtiyac="zzzyok")  # eşleşme yok
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(tmp_path / "yok.db"))
    assert web.istem("backup") == duz


def test_sinav_yalniz_dizin_kanali_modelsiz_ve_kosulu_ayri(monkeypatch, dizin, tmp_path, capsys):
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(dizin))
    monkeypatch.setenv("LONCA_SINAV_GECMIS", str(tmp_path / "gecmis.jsonl"))
    monkeypatch.setattr(ovm.sinav, "_commit", lambda: "x")
    sinav = tmp_path / "s.toml"
    sinav.write_text('[[ihtiyac]]\nkisa = "backup"\ncumle = "I need a backup tool"\n'
                     'kabul = ["restic/restic"]\n')  # fmt: skip
    ovm.main(["--sinav", str(sinav), "--yalniz-dizin"])
    cikti = capsys.readouterr().out
    assert "| kisa-kapali | 1/1" in cikti and "cumle-acik" not in cikti and "backup" not in cikti
    kayit = json.loads((tmp_path / "gecmis.jsonl").read_text())
    assert kayit["kosullar"]["kanal"] == "yalnız dizin" and kayit["model"]["acik"] is False
    monkeypatch.setenv("LONCA_KAYNAK_DOSYA", str(tmp_path / "yok.db"))
    assert "kaynak-dizini" in kd.sinav_tara("backup")["taranamadi"]
