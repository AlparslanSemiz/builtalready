"""Omurga testlerinin ortak verisi: saf kural testlerine dosyadan okunan şema ve kapı listesi."""

import pytest

from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.sema import denetleyici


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
