"""GitHub bağdaştırıcısı: `gh` çağrısı yalnız buradan geçer (omurga §2; `omurga/test_saflik.py`)."""

import shutil

from omurga.baglayicilar.surec import calistir


def repo(ayar):
    """Şirket reposunun `sahip/ad` adı; `ayar` omurga/ayar.toml'un içeriğidir."""
    return f"{ayar['sahip']}/{ayar['repo']}"


def kurulu():
    """`gh` bu makinede kurulu mu."""
    return shutil.which("gh") is not None


def gh(*arg, zaman_asimi=None):
    """gh'yi kabuksuz, liste argümanıyla çalıştırır, stdout döndürür."""
    return calistir(["gh", *arg], zaman_asimi)
