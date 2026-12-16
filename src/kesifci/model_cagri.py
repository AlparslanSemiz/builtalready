"""Keşifçi'nin model çağrısı ve önbelleği (`model.py`'nin ve hakemin altı): şemalı tek soru
abonelikteki resmî Codex CLI'a (göz bağdaştırıcısı `CodexGoz.sor`: boş geçici dizin, salt okur,
`--ephemeral`, istem stdin'den yazılıp kapanır, en küçük ortam, süre kutusu), araçsız Claude'a
(`claude_sor`) ya da verilen sorucuya gider; aile sırası ve düşünce ötekine geçiş `aile.py`'de
(`ailece`). Cevap güvenilmeyen veridir: kalıp dışı öğe düşer (`suz`), şemayla doğrulanır,
kullanıcı önbelleğinde tutulur (depo dışı; anahtar aileyi taşır, Codex'inki eski biçimde;
`TAZELIK`'ten eskisi yeniden sorulur, `taze` önbelleği atlar). `LONCA_MODELSIZ` kapatır."""

import dataclasses
import functools
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

from omurga.kesif import aile, onbellek
from omurga.kesif import paketler as kp
from omurga.kesif._dis import (
    ClaudeKosucu,
    CodexGoz,
    Taranamadi,
    bilesim,
    en_kucuk_ortam,
    json_oku,
    sema,
    toml_oku,
)

ZAMAN_ASIMI = 60  # süre kutusu (sn): cümle sorgusu ≤ 60 sn hedefi
TAZELIK = 30 * 24 * 3600  # saniye: daha eski önbellek kaydı ıskadır (model yeniden sorulur)
CLAUDE_MODEL, CLAUDE_SURE = "sonnet", 45  # araçsız Claude sorusunun olağanı (öneri, hakem)
Sorucu = Callable[[str], dict]


class ModelYok(Exception):
    """Model yolu bu koşuda kullanılamadı (neden iletide); araç modelsiz sürer."""


def suz(veri: dict, sema_adi: str = "kesif_model") -> dict:
    """Şemanın öğe kalıbına uymayan ya da harf veya rakam (Unicode: "çığ" da) taşımayan metin
    öğeleri (denetim karakteri, `:` ile GitHub niteleyicisi, boş ya da yalnız noktalama veya
    simge) koşudan önce düşer; öteki şema ihlali (tür, sayı, uzunluk) kalır ve şema cevabı
    reddeder."""
    if not isinstance(veri, dict):
        return veri
    suzulen, ozellik = dict(veri), sema.oku(sema_adi)["properties"]
    for alan in ("queries", "names"):
        if alan not in ozellik:  # sorgu ve ad taşımayan şema (hakem)
            continue
        kalip = re.compile(ozellik[alan]["items"]["pattern"])
        if isinstance(ogeler := veri.get(alan), list):
            suzulen[alan] = [o for o in ogeler if not isinstance(o, str) or _gecerli(o, kalip)]
    return suzulen


def _gecerli(oge: str, kalip: re.Pattern[str]) -> bool:
    """Öğe şema kalıbına uyar ve en az bir Unicode harf ya da rakam taşır."""
    return bool(kalip.search(oge)) and any(h.isalnum() for h in oge)


def _denetleyici(sema_adi: str = "kesif_model") -> Callable[[dict], list[str]]:
    """Süzülmüş cevabın şema sorunları (göz, önbellek ve `oneri` aynı kuralı görür)."""
    denetle = sema.denetleyici(sema_adi)
    return lambda veri: denetle(suz(veri, sema_adi))


def codex_goz(sema_adi: str, sure: float = ZAMAN_ASIMI, ust: tuple[str, ...] = ()) -> CodexGoz:
    """Keşifçi'nin tek Codex kurulumu (model yolu, hakem, web): bileşim kökünün sarmalayıcısı
    (`bilesim.codex_sarmalayici`; `ocak`ta ayrı kimlik) ya da doğrudan `codex exec`; ölçüm
    `olcum` listesinde. `ust` (`exec`'ten önceki bayraklar, web için `--search`) sarmalayıcıdan
    geçmez: sarmalayıcı varken bu bayrakla kurulum `ModelYok`."""
    sarmalayici = bilesim.codex_sarmalayici(toml_oku("omurga/ayar.toml"))
    if sarmalayici and ust:
        raise ModelYok(f"sarmalayıcı {' '.join(ust)} bayrağını taşımaz")
    return CodexGoz("codex", sema.oku(sema_adi), _denetleyici(sema_adi), en_kucuk_ortam(), [],
                    sure, sarmalayici=sarmalayici, ust_bayraklar=ust)  # fmt: skip


def claude_kosucu(dizin: Path, araclar: str, model: str, sure: float) -> ClaudeKosucu:
    """Keşifçi'nin tek Claude kurulumu (hakem ve web): bileşim kökünün koruyucusundan geçer
    (`bilesim.claude_kosucu`: kalfa ayarı, en küçük ortam, sır yolu yasakları, dış yalıtım;
    yalıtım kapalıyken yalnız okuyan araç, aksi `YalitimHatasi`); model ve süre kutusu çağıranın.
    Araçlı tek koşu web'dir (hakem araçsız): Mac'te o Seatbelt'le sarılır (`web`)."""
    ayar = toml_oku("omurga/ayar.toml")
    kosucu = bilesim.claude_kosucu(ayar, dizin, [], web=bool(araclar), araclar=araclar)
    ortam = dataclasses.replace(kosucu.ortam, zaman_asimi=sure)
    return dataclasses.replace(kosucu, model=model, ortam=ortam)


def codex_sor(istem: str, sema_adi: str = "kesif_model", sure: float = ZAMAN_ASIMI) -> dict:
    """Codex'e tek soru (süre kutusu `sure`); cevap yoksa `ModelYok` (göz bağdaştırıcısının hata
    nedeniyle)."""
    goz = codex_goz(sema_adi, sure)
    olcum = goz.olcum
    veri = goz.sor(istem)
    if veri is None:  # ham hata tabloya girmez: yalnız sınıfı ("codex 3") ya da sınır ve bitişi
        raise ModelYok(aile.neden("codex", str(olcum[-1].get("hata", "cevap yok"))))
    return veri


def claude_sor(
    istem: str, sema_adi: str = "kesif_model", model: str = CLAUDE_MODEL, sure: float = CLAUDE_SURE
) -> dict:
    """Claude'a araçsız tek soru (tek kurulum `claude_kosucu`; `ClaudeKosucu.goz`: araç çağrısı
    görülürse çıktı atılır; yalıtım gerektirmez); cevap yoksa `ModelYok` (yalnız hata sınıfı ya
    da sınır ve bitişi)."""
    with tempfile.TemporaryDirectory(prefix="kesif-claude-") as dizin:
        kosucu = claude_kosucu(Path(dizin), "", model, sure)
        cikti, olcu = kosucu.goz(istem, sema.oku(sema_adi))
    if cikti is None:
        raise ModelYok(aile.neden("claude", str(olcu.get("hata") or "cevap yok"), olcu.get("kota")))
    return cikti


def sorucu(
    aile_: str, sema_adi: str, sure: float | None = None, model: str = CLAUDE_MODEL
) -> Sorucu:
    """Ailenin tek soru işlevi (şema `sema_adi`); süre kutusu verilmezse ailenin olağanı."""
    if aile_ == "codex":
        return functools.partial(codex_sor, sema_adi=sema_adi, sure=sure or ZAMAN_ASIMI)
    return functools.partial(claude_sor, sema_adi=sema_adi, model=model, sure=sure or CLAUDE_SURE)


def _onbellek_oku(yol: Path, denetle: Callable[[dict], list[str]]) -> dict | None:
    """Önbellekteki öneri (`onbellek.oku`: bağ izlenmez); `TAZELIK`'ten eski kayıt ıskadır; bozuk
    ya da şema dışı (zehirli, eski) kayıt silinir ve ıska sayılır (yeniden sorulur)."""

    def gecerli(metin: str) -> bool:
        try:
            return not denetle(json_oku(metin))
        except Taranamadi:
            return False

    kayit = onbellek.oku(yol, TAZELIK, gecerli)
    return None if kayit is None else json_oku(kayit[0])


class Soru(NamedTuple):
    """Tek model sorusu: önbellek anahtarı metni (karması dosya adı), istem ve cevap şeması."""

    anahtar: str
    istem: str
    sema: str


class Cevap(NamedTuple):
    """Ailelerden gelen cevap: veri, tanı notu, cevap veren aile, düşenlerin "aile: neden"i."""

    veri: dict
    not_: str
    aile: str
    dusen: list[str]


def aile_sorusu(soru: Soru, aile_: str) -> Soru:
    """Sorunun ailesine göre önbellek anahtarı: Codex'inki eski biçimde (var olan kayıtlar ve
    sınav geçmişi geçerli kalır), öteki ailenin önüne adı."""
    return soru if aile_ == "codex" else soru._replace(anahtar=f"{aile_}\n{soru.anahtar}")


def _yol(soru: Soru) -> Path:
    karma = hashlib.sha256(soru.anahtar.encode()).hexdigest()[:32]
    return kp.onbellek_dizini() / "model" / f"{karma}.json"


def onbellekten(soru: Soru) -> dict | None:
    """Sorunun taze önbellek cevabı (süzülmüş) ya da None."""
    veri = _onbellek_oku(_yol(soru), _denetleyici(soru.sema))
    return None if veri is None else suz(veri, soru.sema)


def onbellekli(
    soru: Soru, sor: Callable[[str], dict] | None = None, taze: bool = False
) -> tuple[dict, str]:
    """Şemalı tek model cevabı ve tanı notu (boş ya da "önbellek yazılamadı"): önce önbellek
    (`taze` atlar, cevap yine yazılır), yoksa tek çağrı (`sor`; verilmezse Codex, sorunun
    şemasıyla). `LONCA_MODELSIZ` kapatır."""
    if os.environ.get("LONCA_MODELSIZ"):
        raise ModelYok("kapalı (LONCA_MODELSIZ)")
    if not taze and (veri := onbellekten(soru)) is not None:
        return veri, ""
    sor = functools.partial(codex_sor, sema_adi=soru.sema) if sor in (None, codex_sor) else sor
    veri = suz(sor(soru.istem), soru.sema)
    if _denetleyici(soru.sema)(veri):
        raise ModelYok("cevap şemaya uymuyor")
    return veri, onbellek.yaz(_yol(soru), json.dumps(veri, ensure_ascii=False))


def ailece(
    aileler: Sequence[str], soru: Callable[[str], Soru], sor: Callable[[str], Sorucu],
    taze: bool = False,
) -> Cevap:  # fmt: skip
    """Sıralı ailelerden ilk cevap (`soru`, `sor`: ailenin sorusu ve sorucusu; anahtar aileyi
    taşır, ör. `aile_sorusu`): önce her ailenin önbelleği (birinin taze cevabı varsa hiçbir aile
    çağrılmaz; `taze` atlar), sonra `aile.dene` (dolu aile atlanır; düşen aileden sonra aynı istem
    bir kez ötekine). Hepsi düşerse `ModelYok`."""
    if os.environ.get("LONCA_MODELSIZ"):
        raise ModelYok("kapalı (LONCA_MODELSIZ)")
    for a in () if taze else aileler:
        if (veri := onbellekten(soru(a))) is not None:
            return Cevap(veri, "", a, [])

    def cagir(a: str) -> tuple[dict, str]:
        return onbellekli(soru(a), sor(a), taze=True)

    (veri, not_), a, dusen = aile.dene(aileler, cagir, ModelYok)
    return Cevap(veri, not_, a, dusen)
