"""Keşifçi güvenlik sınamaları (kırmızı takım, 15.12 9. tur; ağ sahtedir): dış isteğin kimliği,
dış metnin terminal kaçışı, yazılan kaydının tarihi, önbellek bağları, model cevabı ve depo adının
API yoluna sızması. Her saldırı testinin yanında savunmasız biçimi yakalayan negatif kontrol var."""

import socket
import urllib.request

import pytest

from omurga import ag
from omurga.baglayicilar import surec

YASAK = ("lonca", "alparslan", "alp")


@pytest.fixture(autouse=True)
def _agsiz(monkeypatch):
    def yasak(*_a, **_k):
        raise AssertionError("gerçek ağ")

    monkeypatch.setattr(socket.socket, "connect", yasak)
    monkeypatch.setattr(ag, "kurulu", lambda: False)


class _Cevap:
    """`urlopen` cevabı gibi: gövde bir kez okunur, sonra boş."""

    def __init__(self, govde: bytes) -> None:
        self.govde = govde

    def read(self, _n: int = -1) -> bytes:
        govde, self.govde = self.govde, b""
        return govde

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _yakala(monkeypatch) -> list[urllib.request.Request]:
    istekler: list[urllib.request.Request] = []

    def sahte(istek, **_kw):
        istekler.append(istek)
        return _Cevap(b"{}")

    monkeypatch.setattr(urllib.request, "urlopen", sahte)
    return istekler


def _sizanlar(istek: urllib.request.Request) -> list[str]:
    metin = " ".join(f"{k}: {v}" for k, v in istek.header_items()).lower()
    return [y for y in YASAK if y in metin]


def test_a02_kullanici_ajani_proje_adi_tasimaz(monkeypatch):
    istekler = _yakala(monkeypatch)
    ag.getir("https://hn.algolia.com/api/v1/search?query=markdown")
    ag.github("repos/o/r")  # gh yokken anahtarsız api.github.com
    assert istekler
    for istek in istekler:
        assert not _sizanlar(istek), istek.header_items()


def test_a02_anahtarsiz_istekte_yetki_basligi_yok(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_sahte_deger")
    istekler = _yakala(monkeypatch)
    ag.github("search/repositories", {"q": "x"})
    assert all("authorization" not in dict(i.header_items()) for i in istekler)
    assert all("ghp_sahte" not in i.full_url for i in istekler)


def test_a02_codex_ortami_sir_tasimaz(monkeypatch):
    for ad in ("GH_TOKEN", "GITHUB_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(ad, "sir_deger")
    assert "sir_deger" not in surec.en_kucuk_ortam().values()


def test_a02_kimlik_kontrol():
    """Negatif kontrol: proje adlı başlık taşıyan istek dedektöre yakalanır."""
    istek = urllib.request.Request("https://x.invalid", headers={"User-Agent": "lonca-x"})
    assert _sizanlar(istek) == ["lonca"]
