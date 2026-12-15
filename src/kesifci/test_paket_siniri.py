"""Keşifçi paketinin sınırı: paketten (testler dahil) omurgaya giden her içe alma `_dis`'ten geçer,
ayrı depoya çıkarmada değişecek tek yer orasıdır. Ters yön (omurga pakete yalnız komut tablosundan)
import-linter'ın `protected` sözleşmesindedir (`pyproject.toml`)."""

import grimp

PAKET, KAPI = "omurga.kesif", "omurga.kesif._dis"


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
