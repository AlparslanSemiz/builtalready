"""Omurga testlerinin ortak verisi: saf kural testlerine dosyadan okunan şema ve kapı listesi.
`duman` işaretli testler gerçek model çağırır (pahalı): yalnız `-m duman` ile koşar."""

import pytest

from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.sema import denetleyici


def pytest_configure(config):
    """`duman` işaretini tanıtır."""
    config.addinivalue_line("markers", "duman: gerçek model CLI çağrısı; yalnız `-m duman` ile")


def pytest_collection_modifyitems(config, items):
    """`-m` ifadesi `duman` istemiyorsa duman testleri atlanır (CI ve olağan koşu modelsiz)."""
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
