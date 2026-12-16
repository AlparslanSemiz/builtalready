"""Omurga testlerinin ortak verisi: saf kural testlerine dosyadan okunan şema ve kapı listesi.
`duman` işaretli testler gerçek model çağırır (pahalı): yalnız `-m duman` ile koşar. Bekleyen
kabul testleri (`kapi.BEKLEYEN_KABUL`, tabanda kırmızı) yalnız dosyası açıkça verilince koşar.
Test türü işaretleri (D2 `TURLER`) hiçbir yerde kullanılmadığı için söküldü (Sprint 2.5 B 2.6)."""

import os

import pytest

DUMAN_NEDENI = "gerçek model çağrısı: `-m duman` ile koş"


def pytest_configure(config):
    """`duman` işaretini tanıtır. Yerel katalog, taze katalog ve kaynak dizini makinede olsa da
    sınama onları görmez (yolu olmayan dosyaya çevrilir); Keşifçi'nin model yolu kapalıdır (gerçek
    Codex çağrılmaz); isteyen kendi kurar ya da sahtesini verir."""
    os.environ["KESIF_KATALOG"] = "/var/empty/lonca-katalog-yok.db"
    os.environ["KESIF_KAYNAK_DOSYA"] = "/var/empty/lonca-kaynak-dizini-yok.db"
    os.environ["KESIF_TAZE"] = "/var/empty/lonca-taze-yok.db"  # küçük araç kanalının taze katalogu
    os.environ["KESIF_MODELSIZ"] = "1"
    config.addinivalue_line("markers", "duman: gerçek model CLI çağrısı; yalnız `-m duman` ile")


def pytest_collection_modifyitems(config, items):
    """`-m` ifadesi `duman` istemiyorsa duman testleri atlanır (CI ve olağan koşu modelsiz)."""
    if "duman" in (config.getoption("markexpr") or "").replace("not duman", ""):
        return
    atla = pytest.mark.skip(reason=DUMAN_NEDENI)
    for item in items:
        if "duman" in item.keywords:
            item.add_marker(atla)
