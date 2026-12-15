"""GitHub disk önbelleği (`onbellek`, ağsız sahte `_dis.github`): anahtar yol ve parametreyle,
`TAZELIK`'ten eski kayıt ağdan, bağ izlenmez, hata saklanmaz."""

import os
import time

import pytest

from omurga.kesif import _dis, onbellek
from omurga.kesif._dis import Taranamadi


def test_github_onbellegi_bagi_izlemez_hatayi_saklamaz(tmp_path, monkeypatch):
    cagri = []

    def github(yol, parametre=None, ham=False):
        cagri.append(yol)
        if yol == "kopuk":
            raise Taranamadi("ağ yok")
        return f"{yol}:{parametre}:{ham}"

    monkeypatch.setattr(_dis, "github", github)
    with onbellek.acik(tmp_path / "gh") as sayac:
        assert (
            onbellek.github("a", {"q": 1}) == onbellek.github("a", {"q": 1}) == "a:{'q': 1}:False"
        )
        for _ in range(2):
            with pytest.raises(Taranamadi):
                onbellek.github("kopuk")
        (kayit,) = (tmp_path / "gh").iterdir()
        (sahte := tmp_path / "sahte").write_text("SAHTE", encoding="utf-8")
        kayit.unlink()
        kayit.symlink_to(sahte)
        assert onbellek.github("a", {"q": 1}) != "SAHTE"
    assert cagri == ["a", "kopuk", "kopuk", "a"] and sayac["disk"] == 1
    (tmp_path / "dosya").write_text("", encoding="utf-8")
    with onbellek.acik(tmp_path / "dosya" / "alt") as sayac:  # dizin açılamaz: ölümcül değil
        assert onbellek.github("b") == "b:None:False" and sayac["yazilamadi"] == 1
    onbellek.github("a", {"q": 1})  # blok dışında önbellek kapalı: yine ağa gider
    assert cagri[-1] == "a" and len(cagri) == 6


def test_github_onbellegi_parametreye_gore_ayri_bayat_kayit_agdan(tmp_path, monkeypatch):
    """Aynı yol, farklı sorgu iki ayrı kayıt; `TAZELIK`'ten eski kayıt ağdan tazelenir, daha
    yenisi diskten gelir."""
    monkeypatch.setattr(_dis, "github", lambda yol, parametre=None, ham=False: f"{parametre}")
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
