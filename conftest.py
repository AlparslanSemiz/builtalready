"""Omurga testlerinin ortak verisi: saf kural testlerine dosyadan okunan şema ve kapı listesi.
`duman` işaretli testler gerçek model çağırır (pahalı): yalnız `-m duman` ile koşar. Bekleyen
kabul testleri (`kapi.BEKLEYEN_KABUL`, tabanda kırmızı) yalnız dosyası açıkça verilince koşar.
Test türleri tek yerde (`TURLER`, D2): her test bir tür işareti alır (`pytest -m altin`)."""

import re
from functools import cache
from pathlib import Path

import pytest

from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.sema import denetleyici
from omurga.kurallar.kapi import BEKLEYEN_KABUL

BEKLEYEN = (Path(__file__).parent.parent / BEKLEYEN_KABUL).resolve()
# Test türleri (D2): sıra önemli, ilk eşleşen. sozlesme (port ↔ bağdaştırıcı aynı test) sprint 3,
# uctan_uca (karttan birleşmeye gerçek koşu) Sprint 2.5 B'de doğar; ikisinin bugün testi yok.
TURLER = {
    "duman": "gerçek model CLI çağrısı; yalnız `-m duman` ile",
    "altin": "kayıtlı gerçek çıktı dosyasıyla (omurga/ornek/) beklenen sonuç",
    "bilerek_yanlis": "tuzak ve ret örneği: kapı, kural ya da bağdaştırıcı reddetmeli",
    "sozlesme": "port ile bağdaştırıcı aynı sözleşme testinden geçer (sprint 3)",
    "uctan_uca": "karttan birleşmeye gerçek yol (Sprint 2.5 B)",
    "birim": "geri kalan: saf kural ya da sahte portlu akış",
}
ALTIN = re.compile(r"omurga/ornek/")
BILEREK_YANLIS = re.compile(
    r"_(ret|kirmizi|kapali|bozuk|kacis|kacmaz|reddedilir|yasak|celis\w*)(_|$)"
)


@cache
def _altin_modul(yol: str) -> bool:
    return bool(ALTIN.search(Path(yol).read_text(encoding="utf-8")))


def tur_bul(item: pytest.Item) -> str:
    """Testin tek türü (TURLER): `duman` işaretli; ret örneği adından; altın kayıtlı örnek okuyan
    modülde; geri kalanı birim."""
    if "duman" in item.keywords:
        return "duman"
    if BILEREK_YANLIS.search(getattr(item, "originalname", item.name)):
        return "bilerek_yanlis"
    return "altin" if _altin_modul(str(item.path)) else "birim"


def bekleyen_atlanir(yol: Path, acik: set[Path]) -> bool:
    """Bekleyen kabul dizinindeki dosya, komut satırında açıkça verilmediyse hiç toplanmaz."""
    return BEKLEYEN in yol.resolve().parents and yol.resolve() not in acik


def pytest_ignore_collect(collection_path, config):
    """Bekleyen kabul testi toplanmaz (içe alma hatası da `birim`'i kırmaz); kararsızsa None."""
    acik = {(config.invocation_params.dir / a.split("::", 1)[0]).resolve() for a in config.args}
    return True if bekleyen_atlanir(collection_path, acik) else None


def pytest_configure(config):
    """`duman` işaretini tanıtır."""
    for tur, aciklama in TURLER.items():
        config.addinivalue_line("markers", f"{tur}: {aciklama}")


def pytest_collection_modifyitems(config, items):
    """Her teste tür işareti; `-m` ifadesi `duman` istemiyorsa duman testleri atlanır (CI ve olağan
    koşu modelsiz)."""
    for item in items:
        item.add_marker(tur_bul(item))
    if "duman" in (config.getoption("markexpr") or "").replace("not duman", ""):
        return
    atla = pytest.mark.skip(reason="gerçek model çağrısı: `-m duman` ile koş")
    for item in items:
        if "duman" in item.keywords:
            item.add_marker(atla)


@pytest.fixture(scope="session")
def brif_semasi():
    """omurga/sema/brif.json denetleyicisi."""
    return denetleyici("brif")


@pytest.fixture(scope="session")
def kilitli():
    """ayar.toml `[kapi] kilitli`: işçinin hiç yazamadığı yollar."""
    return tuple(toml_oku("omurga/ayar.toml")["kapi"]["kilitli"])


@pytest.fixture(scope="session")
def ek_goz():
    """ayar.toml `[kapi] ek_goz`: işçinin yazıp ek göz istediği yollar."""
    return tuple(toml_oku("omurga/ayar.toml")["kapi"]["ek_goz"])
