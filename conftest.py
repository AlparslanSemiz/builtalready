"""Omurga testlerinin ortak verisi: saf kural testlerine dosyadan okunan şema ve kapı listesi.
`duman` işaretli testler gerçek model çağırır (pahalı): yalnız `-m duman` ile koşar. Bekleyen
kabul testleri (`kapi.BEKLEYEN_KABUL`, tabanda kırmızı) yalnız dosyası açıkça verilince koşar.
Test türü işaretleri (D2 `TURLER`) hiçbir yerde kullanılmadığı için söküldü (Sprint 2.5 B 2.6)."""

import os
from pathlib import Path

import pytest

from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.sema import denetleyici
from omurga.kurallar.kapi import BEKLEYEN_KABUL

BEKLEYEN = (Path(__file__).parent.parent / BEKLEYEN_KABUL).resolve()
DUMAN_NEDENI = "gerçek model çağrısı: `-m duman` ile koş"


def bekleyen_atlanir(yol: Path, acik: set[Path]) -> bool:
    """Bekleyen kabul dizinindeki dosya, komut satırında açıkça verilmediyse hiç toplanmaz."""
    return BEKLEYEN in yol.resolve().parents and yol.resolve() not in acik


def pytest_ignore_collect(collection_path, config):
    """Bekleyen kabul testi toplanmaz (içe alma hatası da `birim`'i kırmaz); kararsızsa None."""
    acik = {(config.invocation_params.dir / a.split("::", 1)[0]).resolve() for a in config.args}
    return True if bekleyen_atlanir(collection_path, acik) else None


def pytest_configure(config):
    """`duman` işaretini tanıtır. Yerel katalog, taze katalog ve kaynak dizini makinede olsa da
    sınama onları görmez (yolu olmayan dosyaya çevrilir); Keşifçi'nin model yolu kapalıdır (gerçek
    Codex çağrılmaz); isteyen kendi kurar ya da sahtesini verir."""
    os.environ["LONCA_KATALOG"] = "/var/empty/lonca-katalog-yok.db"
    os.environ["LONCA_KAYNAK_DOSYA"] = "/var/empty/lonca-kaynak-dizini-yok.db"
    os.environ["LONCA_TAZE"] = "/var/empty/lonca-taze-yok.db"  # küçük araç kanalının taze katalogu
    os.environ["LONCA_MODELSIZ"] = "1"
    config.addinivalue_line("markers", "duman: gerçek model CLI çağrısı; yalnız `-m duman` ile")


def pytest_collection_modifyitems(config, items):
    """`-m` ifadesi `duman` istemiyorsa duman testleri atlanır (CI ve olağan koşu modelsiz)."""
    if "duman" in (config.getoption("markexpr") or "").replace("not duman", ""):
        return
    atla = pytest.mark.skip(reason=DUMAN_NEDENI)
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
