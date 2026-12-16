"""Keşifçi testleri ağa çıkamaz: gerçek HTTPS (`urlopen`, soket, DNS çözümü), `gh` ve Codex
çağrısı testi `pytest.fail` ile kırar; ağ isteyen test kendi sahtesini verir (sahte bu fikstürün
üstüne yazar).
Tarama testleri gerçek `kaynaklar.toml`'a değil küçük sabit kaynak listesine bağlanır; kaynak
dizini testleri küçük dizin dosyasına (`dizin`)."""

import contextlib
import copy
import json
import socket
import sqlite3
import urllib.request
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any, NoReturn

import pytest

from omurga.kesif import aile, kaynak_dizinle, kaynak_kur, kaynaklari, komut, kucuk
from omurga.kesif import katalog as kc
from omurga.kesif import katalog_kur as kur
from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Taranamadi, ag, claude_cli, codex_cli, kaynaklar
from omurga.kesif.kaynak_okur import Satir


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
def agsiz(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Her Keşifçi testinde ağ, Codex ve Claude kapalı; GitHub çağrısı CLI'a değil HTTPS'e;
    kullanıcı önbelleği (model, "dolu" aile işareti) geçici dizinde, süreç içi işaret boş."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "onbellek"))
    monkeypatch.setattr(aile, "DOLU", {})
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


def kaynak_satiri(bolum: str, ad: str, adres: str, aciklama: str = "") -> Satir:
    """Kaynak dizini sınamasının satırı (bölüm adresi bölüm adından)."""
    return Satir(bolum, f"https://h.example#{bolum}", ad, adres, aciklama)


_s = kaynak_satiri
ORTAK = [_s("Misc", f"t{i}", f"https://github.com/o/t{i}", "misc tool") for i in range(45)]
HUBLAR = {  # hub → satırlar; "kopya" "liste-a"nın %100 kopyası (≥ 30 araç): tek sayılmalı
    "liste-a": [*ORTAK, _s("Backup", "restic", "https://github.com/restic/restic", "fast backup"),
                _s("Backup", "borg", "https://borgbackup.org", "dedup backup")],
    "kopya": [*ORTAK, _s("Backup", "restic", "https://github.com/restic/restic", "backup")],
    "liste-b": [_s("Backup tools", "restic", "https://github.com/restic/restic", "backup"),
                _s("Backup tools", "kopia", "https://github.com/kopia/kopia", "backup sync"),
                _s("Backup tools", "borg", "https://www.borgbackup.org/", "backup")],
    "buyuk": [*(_s("Her sey", f"m{i}", f"https://m{i}.example", "misc") for i in range(96)),
              *(_s("Her sey", f"y{i}", f"https://y{i}.example", "backup") for i in range(4))],
    "soru": [Satir("Need backup", "https://q.example/1", "Need backup", "https://q.example/1",
                   "backup question")],
    "sahte": [Satir("Backup", "https://baska.example/#b", "x", "https://baska.example/#b",
                    "backup")],
}  # fmt: skip
HUB_ADRESI = {"soru": "https://q.example", "sahte": "https://h.example"}


@pytest.fixture
def dizin(tmp_path: Path) -> Path:
    """Küçük katalog (yalnız restic) ve kurucuyla kaynak dizini dosyası."""
    katalog = tmp_path / "katalog.db"
    with contextlib.closing(sqlite3.connect(katalog)) as k:
        k.execute("CREATE TABLE repo(ad TEXT, yildiz INT)")
        k.execute("INSERT INTO repo VALUES ('restic/restic', 30000)")
        k.commit()
    yol = tmp_path / "dizin.db"
    with contextlib.closing(kaynak_kur.ac(yol)) as b:
        for hub, satirlar in HUBLAR.items():
            adres = HUB_ADRESI.get(hub, "https://h.example")
            kd.yaz(b, hub, kd.Hub(hub, adres, "kayit", "CC-BY-SA-4.0"), satirlar)
        kaynak_dizinle.dizinle(b, katalog)
    return yol


def sahte_github(
    monkeypatch: pytest.MonkeyPatch,
    yeni_ad: dict[str, str] | None = None,
    **durum: Collection[str],
) -> list[str]:
    """Canlı doğrulamanın sahte GitHub repo ucu: `durum["yok"]` 404, `durum["hata"]` 502, öteki
    depolar 10 yıldızla (`durum["arsivli"]` arşivli; `yeni_ad` eski → yeni: taşınmış depo).
    Çağrılan depoları döner."""
    cagri: list[str] = []

    def oku(yol: str, *_: object, **__: object) -> str:
        depo = yol.removeprefix("repos/")
        cagri.append(depo)
        if depo in durum.get("yok", ()) or depo in durum.get("hata", ()):
            raise Taranamadi("github", None, ag.Http(404 if depo in durum.get("yok", ()) else 502))
        ad = (yeni_ad or {}).get(depo, depo)
        arsiv = depo in durum.get("arsivli", ())
        return json.dumps({"full_name": ad, "stargazers_count": 10, "archived": arsiv})

    monkeypatch.setattr(kaynaklari, "gh_oku", oku)
    return cagri


TAZE = [  # id, ad, açıklama, konular, yıldız, lisans, dil, itme, arşiv: donmuş katalogda yok
    (1, "t/bir", "split pdf pages fast", None, 12, "mit", "Go", "2026-11-01", 0),
    (2, "t/iki", "split pdf pages tool", None, 11, "mit", "Go", "2026-11-01", 0),
    (3, "t/uc", "split pdf pages cli", None, 10, "mit", "Go", "2026-11-01", 0),
]


@pytest.fixture
def taze(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Taze katalog dosyası (`TAZE`); "split pdf" sorgusunda kanalın sırası (küçük araç puanı)."""
    yol = tmp_path / "taze.db"
    kur.yaz(yol, TAZE, {}, {"tarih": "2026-12-01"})
    monkeypatch.setenv("LONCA_TAZE", str(yol))
    return [a["ad"] for a in kucuk.kanallar("split pdf", {})["taze"]]
