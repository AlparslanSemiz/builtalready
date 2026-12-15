"""Kalıcı sınav (`omurga once-var-mi --sinav <dosya> [--ayrinti] [--onbellek]`): sınav dosyasını
(depo dışında; biçim `kurallar/sinav.sorular`) kısa ve cümle sorgusu için, model kapalı ve açık
ayrı ayrı koşar; ilk 10 ve ilk 3 özetini basar. Her koşu geçmiş dosyasına (`gecmis_yolu`) tarih,
commit, sınav özeti (içerik karması), kip ve sayılarla eklenir; aynı sınavın bir önceki koşusuyla
fark gösterilir. Varsayılan çıktı sorgu metni ve depo adı basmaz (`--ayrinti` basar). Model kipi
yalnız cümle sorgusunu değiştirir: kısa sorgu iki kipte bir kez taranır."""

import hashlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from omurga.kesif import model as km
from omurga.kesif import onbellek
from omurga.kesif import paketler as kp
from omurga.kesif._dis import KOK, Hata, Taranamadi, calistir, json_oku, toml_oku
from omurga.kesif.kurallar import sinav as kural
from omurga.kesif.kurallar.olcum import BASLIK, model_ozeti

Tara = Callable[[str, bool], dict[str, Any]]  # (sorgu, model açık mı) → `once_var_mi.tara` sonucu


def gecmis_yolu() -> Path:
    """Geçmiş dosyası (depo dışı): `LONCA_SINAV_GECMIS` ya da `~/.cache/lonca/sinav/` altında
    `gecmis.jsonl`."""
    if yol := os.environ.get("LONCA_SINAV_GECMIS"):
        return Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(kok) / "lonca" / "sinav" / "gecmis.jsonl"


def kos(yol: Path, tara: Tara, ayrinti: bool = False, onbellekli: bool = False) -> None:
    """Sınavı koşar, özeti basar, geçmişe ekler."""
    if not yol.is_file():
        raise SystemExit("once-var-mi --sinav: sınav dosyası yok")
    ozet = hashlib.sha256(yol.read_bytes()).hexdigest()[:16]
    try:
        sorular = kural.sorular(toml_oku(yol))
    except ValueError as hata:  # TOML ayrıştırma hatası da ValueError; ileti metin taşımaz
        raise SystemExit(f"once-var-mi --sinav: dosya biçim dışı: {hata}") from hata
    with onbellek.acik(kp.onbellek_dizini() / "github" if onbellekli else None) as sayac:
        olcumler, model_sonuclari = olc(sorular, tara)
    kayit = {
        "tarih": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": _commit(),
        "sinav": ozet,
        "kip": {"onbellek": onbellekli, "modelsiz_ortam": bool(os.environ.get("LONCA_MODELSIZ"))},
        "soru": len(sorular),
        "sayilar": kural.sayilar(olcumler),
    }
    onceki = son_kosu(gecmis_yolu(), ozet)
    print(_rapor(kayit, onceki, model_ozeti(model_sonuclari, True), sayac if onbellekli else None))
    print(f"\n{kural.soru_tablosu(sorular, olcumler)}")
    if ayrinti:
        print(f"\n{BASLIK}\n|---|---|---|---|---|---|")
        print(
            "\n".join(f"| {o['no']} {o['kip']}: " + " | ".join(o["satir"]) + " |" for o in olcumler)
        )
    ekle(gecmis_yolu(), kayit)


def olc(sorular: list[kural.Soru], tara: Tara) -> tuple[list[kural.Olcum], list[dict[str, Any]]]:
    """Her soru × kip; kısa sorgu (model görmez) iki kipte bir kez taranır. Model açık cümle
    sonuçları ayrıca döner (model yolu gerçekten kullanıldı mı)."""
    olcumler, bellek = [], {}
    for soru in sorular:
        for tur, model in kural.KIPLER:
            if not (metin := soru[tur]):
                continue
            anahtar = (metin, model and km.cumle_mi(metin))
            if anahtar not in bellek:
                bellek[anahtar] = tara(metin, model)
            olcumler.append(kural.olcum(soru, tur, model, bellek[anahtar]))
    return olcumler, [s for (_, model), s in bellek.items() if model]


def _rapor(kayit: dict, onceki: dict | None, model: str, sayac: dict[str, int] | None) -> str:
    satirlar = [
        f"Sınav {kayit['sinav']}: {kayit['soru']} soru · commit {kayit['commit']}",
        model,
        f"GitHub önbelleği: açık ({sayac['disk']} diskten, {sayac['ag']} ağdan)"
        if sayac is not None
        else "GitHub önbelleği: kapalı",
    ]
    if onceki:
        satirlar.append(f"Fark: önceki koşuya göre ({onceki['tarih']}, commit {onceki['commit']})")
    else:
        satirlar.append("Fark: bu sınavın önceki koşusu yok")
    once = onceki.get("sayilar") if onceki else None
    return "\n".join([*satirlar, "", kural.ozet_tablosu(kayit["sayilar"], once)])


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
    """Aynı sınavın (içerik karması) geçmişteki son kaydı; bozuk satır atlanır."""
    son = None
    try:
        satirlar = yol.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for satir in satirlar:
        try:
            kayit = json_oku(satir)
        except Taranamadi:
            continue
        if kayit.get("sinav") == ozet and isinstance(kayit.get("sayilar"), dict):
            son = kayit
    return son


def ekle(yol: Path, kayit: dict[str, Any]) -> None:
    """Geçmiş dosyasına tek satır ekler (dizin yoksa açılır)."""
    yol.parent.mkdir(parents=True, exist_ok=True)
    with yol.open("a", encoding="utf-8") as dosya:
        dosya.write(json.dumps(kayit, ensure_ascii=False, sort_keys=True) + "\n")
