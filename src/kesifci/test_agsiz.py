"""Keşifçi test altyapısı (`conftest`): ağa, GitHub'a ve Codex'e çıkan çağrı testi kırar; sabit
kaynak listesi gerçek `kaynaklar.toml` yerine geçer."""

import socket
import urllib.request
from typing import Any

import pytest

from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import ag, codex_cli


def test_ag_github_ve_codex_cagrisi_testi_kirar(agsiz):
    assert agsiz is None  # kendiliğinden (autouse) kurulur
    kos: Any = codex_cli.kos  # sahtesi her argümanı alır
    cagrilar = (
        lambda: urllib.request.urlopen("https://example.com"),
        lambda: socket.create_connection(("example.com", 443), timeout=1),
        lambda: socket.getaddrinfo("example.com", 443),
        lambda: ag.github("search/repositories", {"q": "x"}),
        lambda: kos(["codex", "exec"]),
    )
    for cagri in cagrilar:
        with pytest.raises(pytest.fail.Exception, match="ağa çıkmaya çalıştı"):
            cagri()


def test_bos_ag_sabit_kaynaklarla_tarar(bos_ag):
    assert ovm.kaynaklar.yukle() is bos_ag
    sonuc = ovm.tara("secret scanner")
    assert {"github-arama", "hn", "awesome"} <= set(sonuc["bakilan_kaynaklar"])
    assert sonuc["adaylar"] == []
