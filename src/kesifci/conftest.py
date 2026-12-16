"""Keşifçi testleri ağa çıkamaz: gerçek HTTPS (`urlopen`, soket, DNS çözümü), `gh` ve Codex
çağrısı testi `pytest.fail` ile kırar; ağ isteyen test kendi sahtesini verir (sahte bu fikstürün
üstüne yazar).
Tarama testleri gerçek `kaynaklar.toml`'a değil küçük sabit kaynak listesine bağlanır."""

import copy
import socket
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest

from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import komut
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import ag, claude_cli, codex_cli, kaynaklar


def _kaynak(ad: str, tarama: str, alan: str = "genel") -> dict[str, Any]:
    url = f"https://github.com/ornek/{ad}" if tarama == "awesome" else f"https://{ad}.example"
    return {"ad": ad, "url": url, "alan": alan, "durum": "kullaniliyor", "ne_icin": ad,
            "tarama": tarama}  # fmt: skip


KAYNAKLAR = {  # gerçek kaynakların küçük, sabit kopyası: her tarama türünden bir genel kaynak
    "kaynak": [
        *(_kaynak(ad, tur) for ad, tur in (
            ("github-arama", "github-arama"), ("hn", "hn"), ("npm", "npm"), ("crates.io", "crates"),
            ("homebrew", "brew"), ("ossinsight-katalog", "katalog"), ("ecosyste.ms", "ecosystems"),
            ("deps.dev", "depsdev"), ("awesome", "awesome"))),
        _kaynak("awesome-claude-code", "awesome", "omurga")
        | {"url": "https://github.com/hesreallyhim/awesome-claude-code"},
        {"ad": "cc-safety-net", "url": "https://github.com/kenryu42/cc-safety-net",
         "alan": "omurga", "durum": "dene", "ne_icin": "Yıkıcı komut ve sır okumayı keser"},
    ],
    "elenen": [],
    "yazilan": [],
}  # fmt: skip


def _yasak(ne: str) -> Callable[..., NoReturn]:
    def cagri(*_: object, **__: object) -> NoReturn:
        pytest.fail(f"test ağa çıkmaya çalıştı ({ne}); sahtesini ver")

    return cagri


@pytest.fixture(autouse=True)
def agsiz(monkeypatch: pytest.MonkeyPatch) -> None:
    """Her Keşifçi testinde ağ, Codex ve Claude kapalı; GitHub çağrısı CLI'a değil HTTPS'e."""
    monkeypatch.setattr(urllib.request, "urlopen", _yasak("https"))
    monkeypatch.setattr(ag.ACICI, "open", _yasak("https"))
    monkeypatch.setattr(socket.socket, "connect", _yasak("soket"))
    monkeypatch.setattr(socket, "getaddrinfo", _yasak("dns"))  # bağlantıdan önce ad çözümü de
    monkeypatch.setattr(ag, "kurulu", lambda: False)  # GitHub çağrısı `gh` yerine HTTPS'e
    monkeypatch.setattr(codex_cli, "kos", _yasak("codex"))
    monkeypatch.setattr(claude_cli, "kos", _yasak("claude"))  # hakemin ve web'in Claude yolu
    for ad in ("LONCA_WEB", "LONCA_HAKEM", "LONCA_SINAV_WEB"):  # varsayılan kapalı
        monkeypatch.delenv(ad, raising=False)
    monkeypatch.setattr(
        komut, "hiz_ac", lambda: None
    )  # kalıcı önbellek ve hak okuması: kendi testi


@pytest.fixture
def sabit_kaynaklar(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`kaynaklar.yukle` küçük sabit listeyi (`KAYNAKLAR`, teste özel kopya) verir."""
    veri = copy.deepcopy(KAYNAKLAR)
    monkeypatch.setattr(kaynaklar, "yukle", lambda: veri)
    return veri


@pytest.fixture
def bos_ag(monkeypatch: pytest.MonkeyPatch, sabit_kaynaklar: dict[str, Any]) -> dict[str, Any]:
    """Sabit kaynaklarla (döner) tarama; GitHub ve HTTPS boş cevap, Homebrew dizini boş."""
    for modul in (ovm, ovm.kk):
        monkeypatch.setattr(modul, "github", lambda *_, **__: '{"items": []}')
    monkeypatch.setattr(ovm.kk, "getir", lambda *_, **__: "{}")
    monkeypatch.setattr(ovm.kp, "brew_dizini", lambda: ([], None))
    return sabit_kaynaklar


SATIRLAR = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv
    (1, "caddyserver/caddy", "web server", "https", 60000, "apache-2.0", "Go", "2026-12-01", 0),
    (2, "baska/caddy", "kopya", None, 50, "mit", "Go", "2026-01-01", 0),
    (3, "a/b_c", "alt çizgili", None, 10, "mit", "Go", "2026-01-01", 0),
    (4, "a/bxc", "benzer ad", None, 99999, "mit", "Go", "2026-01-01", 0),
    (5, "z/supercaddy", "ad sonu benzer", None, 999999, "mit", "Go", "2026-01-01", 0),
]


@pytest.fixture
def modelli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Model yolu açık (conftest kapatır), önbellek ve katalog geçici dizinde."""
    monkeypatch.delenv("LONCA_MODELSIZ")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "onbellek"))
    katalog = tmp_path / "katalog.db"
    kur.yaz(katalog, SATIRLAR, {}, {"kaynak": kc.ATIF})
    monkeypatch.setenv("LONCA_KATALOG", str(katalog))
    return katalog
