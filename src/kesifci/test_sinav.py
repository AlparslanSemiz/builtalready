"""Kalıcı sınav komutu (ağsız, sahte `tara`): varsayılan çıktı yalnız sayı ve soru numarası taşır,
kısa sorgu iki kipte bir kez taranır, geçmişe eklenir ve aynı sınavın önceki koşusuyla fark yazılır;
GitHub önbelleği açıkken aynı çağrı ağa ikinci kez gitmez, hata önbelleğe girmez."""

import pytest

from omurga.kesif import _dis, onbellek, sinav
from omurga.kesif._dis import Taranamadi
from omurga.kesif.kurallar import temel

SINAV = """
[[ihtiyac]]
kisa = "gizli kisa"
cumle = "I need a secret tool that does many different useful things for me"
kabul = ["sahip/dogru"]
zorluk = "zor"
"""


def sahte_tara(cagrilar, bulunan):
    def tara(metin, model):
        cagrilar.append((metin, model))
        adaylar = [temel.bos_aday("x/y", "")]
        if metin in bulunan:
            adaylar.append(temel.bos_aday("sahip/dogru", ""))
        return {"adaylar": adaylar, "bakilan_kaynaklar": ["hn"], "taranamadi": {}, "model": ""}

    return tara


def test_sinav_metin_basmaz_kisa_bir_kez_gecmis_ve_fark(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LONCA_SINAV_GECMIS", str(tmp_path / "gecmis.jsonl"))
    (dosya := tmp_path / "s.toml").write_text(SINAV, encoding="utf-8")
    cagrilar = []
    sinav.kos(dosya, sahte_tara(cagrilar, {"gizli kisa"}))
    cikti = capsys.readouterr().out
    assert "önceki koşusu yok" in cikti and "| kisa-kapali | 1/1 | 1/1 | 0 |" in cikti
    assert "| cumle-acik | 0/1 | 0/1 | 0 |" in cikti and "| 1 | zor | 2* | 2* | - | - |" in cikti
    assert "gizli" not in cikti and "secret" not in cikti and "sahip/dogru" not in cikti
    assert [m for _, m in cagrilar] == [False, False, True]  # kısa sorgu iki kipte tek tarama
    sinav.kos(dosya, sahte_tara([], {"gizli kisa", cagrilar[1][0]}), ayrinti=True)
    cikti = capsys.readouterr().out
    assert "| cumle-kapali | 1/1 (+1) | 1/1 (+1) | 0 (=) |" in cikti and "gizli kisa" in cikti
    assert len((tmp_path / "gecmis.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_github_onbellegi_ikinci_cagriyi_diskten_verir_hatayi_saklamaz(tmp_path, monkeypatch):
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append(yol)
        if yol == "kopuk":
            raise Taranamadi("ağ yok")
        return f"{yol}:{parametre}:{ham}"

    monkeypatch.setattr(_dis, "github", github)
    with onbellek.acik(tmp_path) as sayac:
        assert (
            onbellek.github("a", {"q": 1}) == onbellek.github("a", {"q": 1}) == "a:{'q': 1}:False"
        )
        for _ in range(2):
            with pytest.raises(Taranamadi):
                onbellek.github("kopuk")
    assert cagri == ["a", "kopuk", "kopuk"] and sayac == {"disk": 1, "ag": 1}
    onbellek.github("a", {"q": 1})  # blok dışında önbellek kapalı: yine ağa gider
    assert cagri[-1] == "a" and len(cagri) == 4
