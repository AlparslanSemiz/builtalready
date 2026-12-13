"""Omurga testlerinin ortak verisi: saf kural testlerine dosyadan okunan şema ve kapı listesi."""

import pytest

from omurga.baglayicilar.dosya import json_oku, toml_oku


@pytest.fixture(scope="session")
def brif_semasi():
    """omurga/sema/brif.json."""
    return json_oku("omurga/sema/brif.json")


@pytest.fixture(scope="session")
def kilitli():
    """ayar.toml `[kapi] kilitli`: işçinin hiç yazamadığı yollar."""
    return tuple(toml_oku("omurga/ayar.toml")["kapi"]["kilitli"])
