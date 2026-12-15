"""Keşifçi paketinin sınırı: paketten (testler dahil) omurgaya giden her içe alma `_dis`'ten geçer,
ayrı depoya çıkarmada değişecek tek yer orasıdır. Ters yön (omurga pakete yalnız komut tablosundan)
import-linter'ın `protected` sözleşmesindedir (`pyproject.toml`)."""

import ast
from pathlib import Path

import grimp

PAKET, KAPI = "omurga.kesif", "omurga.kesif._dis"
DIZIN = Path(__file__).parent


def sinir_ihlalleri(cizge: grimp.ImportGraph) -> set[tuple[str, str]]:
    """Kapı dışından omurgaya giden içe almalar: (paket modülü, içe aldığı omurga modülü)."""

    def icinde(m: str) -> bool:
        return m == PAKET or m.startswith(f"{PAKET}.")

    return {
        (m, h)
        for m in cizge.modules
        if icinde(m) and m != KAPI
        for h in cizge.find_modules_directly_imported_by(m)
        if h.split(".")[0] == "omurga" and not icinde(h)
    }


def test_paket_omurgaya_yalniz_dis_kapidan_baglanir():
    assert sinir_ihlalleri(grimp.build_graph("omurga")) == set()


def test_kapidan_gecmeyen_ice_alma_kirmizi():
    """Bilerek-yanlış: kapıyı atlayan içe alma yakalanır; kapının kendisi ve paket içi serbest."""
    cizge = grimp.ImportGraph()
    cizge.add_import(importer="omurga.kesif.katalog", imported="omurga.ag")
    cizge.add_import(importer="omurga.kesif.test_katalog", imported="omurga.baglayicilar.sema")
    cizge.add_import(importer=KAPI, imported="omurga.ag")
    cizge.add_import(importer="omurga.kesif.katalog", imported=KAPI)
    assert sinir_ihlalleri(cizge) == {
        ("omurga.kesif.katalog", "omurga.ag"),
        ("omurga.kesif.test_katalog", "omurga.baglayicilar.sema"),
    }


def kapi_sorunlari(kapi: str, kullanilan: set[str]) -> list[str]:
    """Kapı yalnız içe alma ve `__all__`'dır; `__all__` içe alınan adlarla aynı, her ad pakette
    kullanılır."""
    govde = ast.parse(kapi).body
    alinan = {a.asname or a.name for d in govde if isinstance(d, ast.ImportFrom) for a in d.names}
    sorun = [
        f"satır {d.lineno}: içe alma değil"
        for d in govde[1:]
        if not isinstance(d, ast.ImportFrom)
        and not (isinstance(d, ast.Assign) and ast.unparse(d.targets[0]) == "__all__")
    ]
    dis = next((d.value for d in govde if isinstance(d, ast.Assign)), None)
    if not isinstance(dis, ast.List) or {ast.literal_eval(e) for e in dis.elts} != alinan:
        sorun.append("__all__ içe alınan adlarla aynı değil")
    return sorun + [f"kullanılmıyor: {ad}" for ad in sorted(alinan - kullanilan)]


def _kapidan_kullanilan() -> set[str]:
    adlar = set()
    for yol in DIZIN.rglob("*.py"):
        for d in ast.walk(ast.parse(yol.read_text(encoding="utf-8"))):
            if isinstance(d, ast.ImportFrom) and d.module == KAPI:
                adlar |= {a.name for a in d.names}
            elif isinstance(d, ast.Attribute) and ast.unparse(d.value) == "_dis":
                adlar.add(d.attr)
    return adlar


def test_kapi_yalniz_kullanilan_adlari_yeniden_disa_verir():
    assert (
        kapi_sorunlari((DIZIN / "_dis.py").read_text(encoding="utf-8"), _kapidan_kullanilan()) == []
    )


def test_kapiya_is_ya_da_kullanilmayan_ad_kirmizi():
    """Bilerek-yanlış: kapıda işlev, `__all__` dışı ad ve kullanılmayan ad yakalanır."""
    kod = '"""k."""\nfrom a import b, c\n__all__ = ["b"]\n\n\ndef f():\n    return 1\n'
    assert kapi_sorunlari(kod, {"b"}) == [
        "satır 6: içe alma değil",
        "__all__ içe alınan adlarla aynı değil",
        "kullanılmıyor: c",
    ]
