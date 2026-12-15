"""Kalıcı sınav (`omurga once-var-mi --sinav <dosya> [--ayrinti] [--onbellek] [--modelsiz]`): sınav
dosyasını (depo dışında; biçim `kurallar/sinav.sorular`) kısa ve cümle sorgusu için, model kapalı ve
açık ayrı ayrı koşar (`--modelsiz`: yalnız kapalı kollar); ilk 10 ve ilk 3 özetini basar. Her koşu
geçmiş dosyasına (`gecmis_yolu`) tarih, commit, sınav özeti (içerik karması), kip, model durumu ve
sayılarla eklenir (sorgu metni ve depo adı yazılmaz); aynı sınavın bir önceki koşusuyla fark
gösterilir. Varsayılan çıktı sorgu metni ve depo adı basmaz (`--ayrinti` basar). Kısa sorgu (model
görmez) iki kipte bir kez taranır. Geçmiş ya da önbellek yazılamazsa sonuç yine basılır, not
düşer."""

import argparse
import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from omurga.kesif import model as km
from omurga.kesif import onbellek
from omurga.kesif import paketler as kp
from omurga.kesif._dis import KOK, Hata, Taranamadi, calistir, json_oku, sema, toml_oku
from omurga.kesif.kurallar import sinav as kural
from omurga.kesif.kurallar.olcum import BASLIK, model_durumu, model_ozeti, olcum_raporu

ALTIN = "omurga/kesif/altin_sorgular.toml"
Tara = Callable[[str, bool], dict[str, Any]]  # (sorgu, model açık mı) → `once_var_mi.tara` sonucu


@dataclass(frozen=True)
class Ayar:
    """Koşu seçenekleri: ayrıntılı çıktı, GitHub önbelleği, model açık kollar."""

    ayrinti: bool = False
    onbellek: bool = False
    model: bool = True


def bayraklar(ayr: argparse.ArgumentParser) -> None:
    """`once-var-mi` ayrıştırıcısına sınav bayrakları."""
    ayr.add_argument("--sinav", type=Path, help="sınav dosyası: ilk 10/ilk 3, iki kip, geçmiş")
    ayr.add_argument("--ayrinti", action="store_true", help="--sinav: sorgu ve depo adını da bas")
    ayr.add_argument("--onbellek", action="store_true", help="--sinav: GitHub cevabı diskten")


def altin(tara: Tara, model: bool = True) -> NoReturn:
    """`--olc`: altın sette (`ALTIN`) ilk 10 isabeti; çıkış: 0 GEÇER, 1 KALDI, 2 ÖLÇÜLEMEDİ
    (`olcum.olcum_raporu`). Canlı koşudur, ağ ister; CI'da koşmaz (kota). Yıldızlar ve ağ
    cevabı önbelleği kullanılmaz (ölçüm kişiye bağlı olmasın); yerel dizinler kullanılır: Homebrew
    önbelleği (≤ 1 gün taze) ve varsa yerel katalog (`katalog`, donmuş döküm). Model yolu
    (`model`, `--modelsiz` kapatır) A-B için ayrı koşulur; model cevabı kullanıcı önbelleğindedir
    (aynı cümleye ikinci koşu modeli çağırmaz)."""
    veri = toml_oku(ALTIN)
    if sorunlar := sema.denetleyici("altin_sorgular")(veri):
        raise SystemExit(f"once-var-mi: {ALTIN} şemaya uymuyor: {sorunlar}")
    ciftler = [(s, tara(s["metin"], model)) for s in veri["sorgu"]]
    rapor, kod = olcum_raporu(ciftler)
    print(f"{model_ozeti([r for _, r in ciftler], model)}\n\n{rapor}")
    raise SystemExit(kod)


def gecmis_yolu() -> Path:
    """Geçmiş dosyası (depo dışı): `LONCA_SINAV_GECMIS` ya da `~/.cache/lonca/sinav/` altında
    `gecmis.jsonl`."""
    if yol := os.environ.get("LONCA_SINAV_GECMIS"):
        return Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(kok) / "lonca" / "sinav" / "gecmis.jsonl"


def kos(yol: Path, tara: Tara, ayar: Ayar | None = None) -> None:
    """Sınavı koşar, özeti basar, geçmişe ekler."""
    ayar = ayar or Ayar()
    ozet, sorular = _oku(yol)
    dizin = kp.onbellek_dizini() / "github" if ayar.onbellek else None
    with onbellek.acik(dizin) as sayac:
        olcumler, model_sonuclari = olc(sorular, tara, ayar.model)
    kullanildi, dusen = model_durumu(model_sonuclari)
    kayit = {
        "tarih": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": _commit(),
        "sinav": ozet,
        "kip": {
            "onbellek": ayar.onbellek,
            "modelsiz_ortam": bool(os.environ.get("LONCA_MODELSIZ")),
        },
        "model": {"acik": ayar.model, "kullanildi": kullanildi, "dustu": len(dusen)},
        "soru": len(sorular),
        "sayilar": kural.sayilar(olcumler, kural.kipler(ayar.model)),
    }
    once, notu = kural.karsilastirma(kayit, son_kosu(gecmis_yolu(), ozet))
    print(f"Sınav {ozet}: {len(sorular)} soru · commit {kayit['commit']}")
    print(model_ozeti(model_sonuclari, ayar.model))
    print(_onbellek_notu(dict(sayac) if ayar.onbellek else None))
    print(f"{notu}\n\n{kural.ozet_tablosu(kayit['sayilar'], once)}")
    print(f"\n{kural.soru_tablosu(sorular, olcumler)}")
    if ayar.ayrinti:
        print(f"\n{BASLIK}\n|---|---|---|---|---|---|")
        print(
            "\n".join(f"| {o['no']} {o['kip']}: " + " | ".join(o["satir"]) + " |" for o in olcumler)
        )
    if hata := ekle(gecmis_yolu(), kayit):
        print(f"\nNot: geçmişe yazılamadı ({hata}); sonuç yukarıda")


def _oku(yol: Path) -> tuple[str, list[kural.Soru]]:
    """(içerik karması, sorular); dosya yoksa ya da biçim dışıysa ileti metin taşımadan çıkar."""
    try:
        ozet = hashlib.sha256(yol.read_bytes()).hexdigest()[:16]
        return ozet, kural.sorular(toml_oku(yol))
    except OSError as hata:
        raise SystemExit("once-var-mi --sinav: sınav dosyası okunamadı") from hata
    except ValueError as hata:  # TOML ayrıştırma hatası da ValueError; ileti metin taşımaz
        raise SystemExit(f"once-var-mi --sinav: dosya biçim dışı: {hata}") from hata


def olc(
    sorular: list[kural.Soru], tara: Tara, model: bool = True
) -> tuple[list[kural.Olcum], list[dict[str, Any]]]:
    """Her soru × kip; kısa sorgu (model görmez) iki kipte bir kez taranır. Model açık cümle
    sonuçları ayrıca döner (model yolu gerçekten kullanıldı mı)."""
    olcumler, bellek = [], {}
    for soru in sorular:
        for tur, acik in kural.kipler(model):
            if not (metin := soru[tur]):
                continue
            anahtar = (metin, acik and km.cumle_mi(metin))
            if anahtar not in bellek:
                bellek[anahtar] = tara(metin, acik)
            olcumler.append(kural.olcum(soru, tur, acik, bellek[anahtar]))
    return olcumler, [s for (_, acik), s in bellek.items() if acik]


def _onbellek_notu(sayac: dict[str, int] | None) -> str:
    if sayac is None:
        return "GitHub önbelleği: kapalı"
    yazilamadi = f", {sayac['yazilamadi']} diske yazılamadı" if sayac["yazilamadi"] else ""
    return f"GitHub önbelleği: açık ({sayac['disk']} diskten, {sayac['ag']} ağdan{yazilamadi})"


def _commit() -> str:
    """Kısa commit; izlenen dosyada işlenmemiş değişiklik varsa `-kirli` eki."""
    git = ["git", "-C", str(KOK)]
    try:
        sha = calistir([*git, "rev-parse", "--short", "HEAD"], 10).strip()
        kirli = calistir([*git, "status", "--porcelain", "--untracked-files=no"], 10).strip()
    except (OSError, Hata):
        return "?"
    return f"{sha}-kirli" if kirli else sha


def son_kosu(yol: Path, ozet: str) -> dict[str, Any] | None:
    """Aynı sınavın (içerik karması) geçmişteki son kaydı. Sembolik bağ, olağan olmayan, okunamayan
    ya da UTF-8 olmayan dosya geçmiş yok sayılır; bozuk satır atlanır."""
    try:
        tanitici = os.open(yol, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(tanitici, encoding="utf-8") as dosya:
            satirlar = dosya.read().splitlines()
    except (OSError, ValueError):
        return None
    son = None
    for satir in satirlar:
        try:
            kayit = json_oku(satir)
        except Taranamadi:
            continue
        if kayit.get("sinav") == ozet and isinstance(kayit.get("sayilar"), dict):
            son = kayit
    return son


def ekle(yol: Path, kayit: dict[str, Any]) -> str | None:
    """Geçmiş dosyasına tek satır ekler (dizin yoksa açılır; hedef bağsa açılmaz). Hata ölümcül
    değil: kısa neden döner."""
    try:
        yol.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        bayrak = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
        with os.fdopen(os.open(yol, bayrak, 0o600), "a", encoding="utf-8") as dosya:
            dosya.write(json.dumps(kayit, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as hata:
        return type(hata).__name__
    return None
