"""Kalıcı sınav (`omurga once-var-mi --sinav <dosya> [--ayrinti] [--onbellek] [--modelsiz]
[--taze-model]`): sınav dosyasını (depo dışında; biçim `kurallar/sinav.sorular`, göreli yol çalışma
dizinine göre) kısa ve cümle sorgusu için, model kapalı ve açık ayrı koşar; model açıkken cümlede
iki taban da (`sinav_kol`: yalnız ad tahmini, yalnız model sorguları). Ölçülemeyen ölçüm bir kez
yeniden denenir, kalan paydadan çıkar (çıkış kodu 2). Her koşu geçmiş dosyasına (`gecmis_yolu`)
tarih, commit, sınav karması, deney koşulları (`kurallar/sinav.KOSUL`), süre, çağrı sayıları,
sayılar ve isabet eden soru numaralarıyla eklenir (sorgu metni ve depo adı yazılmaz); aynı
sınavın aynı koşullardaki önceki koşusuyla fark ve eşli karşılaştırma gösterilir
(`kurallar/sinav_rapor`).
Varsayılan çıktı sorgu metni ve depo adı basmaz (`--ayrinti` basar). Geçmiş ya da önbellek
yazılamazsa sonuç yine basılır, not düşer."""

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from omurga.kesif import amac as kamac
from omurga.kesif import ihtiyac as ki
from omurga.kesif import katalog as kc
from omurga.kesif import kaynak_dizini as kd
from omurga.kesif import onbellek, sinav_kol
from omurga.kesif import paketler as kp
from omurga.kesif._dis import KOK, Hata, Taranamadi, calistir, json_oku, sema, toml_coz, toml_oku
from omurga.kesif.kurallar import sinav as kural
from omurga.kesif.kurallar import sinav_kosul
from omurga.kesif.kurallar import sinav_rapor as rapor
from omurga.kesif.kurallar.olcum import BASLIK, model_durumu, model_ozeti, olcum_raporu
from omurga.kesif.kurallar.temel import hucre, temizle
from omurga.kesif.sinav_kol import Olcer, Tara

ALTIN = "omurga/kesif/altin_sorgular.toml"
DENEY = ("LONCA_DENEY_AMAC", "LONCA_DENEY_HAKEM", "LONCA_HAKEM", "LONCA_HAKEM_MODEL",
         "LONCA_DENEY_DIL", "LONCA_DENEY_ARAMA_BUTCESI", "LONCA_DENEY_TEK_ZENGIN",
         "LONCA_WEB", "LONCA_WEB_HARITA")  # fmt: skip  # koşu koşulu: deney anahtarları


@dataclass(frozen=True)
class Ayar:
    """Koşu seçenekleri: ayrıntılı çıktı, GitHub önbelleği, model açık kollar, model önbelleğini
    atlama, awesome kolu (`--kol`), yalnız kaynak dizini kanalı (`--yalniz-dizin`: ağsız, modelsiz).
    """

    ayrinti: bool = False
    onbellek: bool = False
    model: bool = True
    taze_model: bool = False
    kol: str | None = None
    dizin: bool = False


def bayraklar(ayr: argparse.ArgumentParser) -> None:
    """`once-var-mi` ayrıştırıcısına sınav bayrakları."""
    ayr.add_argument("--sinav", type=Path, help="sınav dosyası: ilk 10/ilk 3, kollar, geçmiş")
    ayr.add_argument("--ayrinti", action="store_true", help="--sinav: sorgu ve depo adını da bas")
    ayr.add_argument("--onbellek", action="store_true", help="--sinav: GitHub cevabı diskten")
    ayr.add_argument("--taze-model", action="store_true", help="--sinav: model önbelleğini atla")
    ayr.add_argument("--yalniz-dizin", action="store_true", help="--sinav: yalnız kaynak dizini")


def ayar(arg: argparse.Namespace) -> Ayar:
    """Ayrıştırılmış `once-var-mi` argümanlarından sınav ayarı."""
    model = not (arg.modelsiz or arg.yalniz_dizin)
    return Ayar(arg.ayrinti, arg.onbellek, model, arg.taze_model, arg.kol, arg.yalniz_dizin)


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
    rapor_, kod = olcum_raporu(ciftler)
    print(f"{model_ozeti([r for _, r in ciftler], model)}\n\n{rapor_}")
    raise SystemExit(kod)


def gecmis_yolu() -> Path:
    """Geçmiş dosyası (depo dışı): `LONCA_SINAV_GECMIS` ya da `~/.cache/lonca/sinav/` altında
    `gecmis.jsonl`."""
    if yol := os.environ.get("LONCA_SINAV_GECMIS"):
        return Path(yol)
    kok = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(kok) / "lonca" / "sinav" / "gecmis.jsonl"


def kos(yol: Path, tara: Tara, ayar_: Ayar | None = None) -> None:
    """Sınavı koşar, özeti basar, geçmişe ekler; ölçülemeyen kaldıysa çıkış kodu 2."""
    ayar_, bas = ayar_ or Ayar(), time.monotonic()
    tara = kd.sinav_tara if ayar_.dizin else tara
    ozet, sorular = _oku(yol)
    dizin = kp.onbellek_dizini() / "github" if ayar_.onbellek else None
    with onbellek.acik(dizin) as gh, sinav_kol.cagri_sayaci() as sayac:
        olcer = Olcer(tara, sayac, ayar_.taze_model)
        olcumler, yeniden = olc(sorular, olcer, kipler_ := _kipler(sorular, ayar_))
    cagri = sayac | ({"github_onbellek": dict(gh)} if ayar_.onbellek else {})
    kullanildi, dusen = model_durumu(olcer.model_sonuclari())
    kayit = {
        "tarih": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": _commit(),
        "sinav": ozet,
        "kosullar": _kosullar(ayar_) | kural.aile_kosulu(olcer.model_cevabi["aile"]),
        "model": {
            "acik": ayar_.model,
            "kullanildi": kullanildi,
            "dustu": len(dusen),
            "dusen_sorular": sorted({o["no"] for o in olcumler if o["model_dustu"]}),
        },
        "model_cevabi": olcer.model_cevabi,
        "soru": len(sorular),
        "sure_sn": round(time.monotonic() - bas, 1),
        "cagri": cagri,
        "yeniden_denenen": yeniden,
        "sayilar": kural.sayilar(olcumler, kipler_),
        "isabet": kural.isabetler(olcumler),
    }
    print(f"Sınav {ozet}: {len(sorular)} soru · commit {kayit['commit']} · {kayit['sure_sn']} sn")
    print(model_ozeti(olcer.model_sonuclari(), ayar_.model))
    _bas(kayit, (sorular, olcumler), son_kosu(gecmis_yolu(), ozet), ayar_.ayrinti)
    if hata := ekle(gecmis_yolu(), kayit):
        print(f"\nNot: geçmişe yazılamadı ({hata}); sonuç yukarıda")
    if kalan := sum(o["durum"] == "olculemedi" for o in olcumler):
        print(f"once-var-mi --sinav: {kalan} ölçüm yeniden denemede de ölçülemedi", file=sys.stderr)
        raise SystemExit(2)


def _bas(
    kayit: dict[str, Any], olcum: tuple[list, list], onceki: dict | None, ayrinti: bool
) -> None:
    """Çağrı ve model cevabı satırı, fark notu, özet, eşli, yok, katman ve soru tabloları."""
    sorular, olcumler = olcum
    once, notu = kural.karsilastirma(kayit, onceki)
    once = once or {}
    if kayit["model"]["acik"]:
        c = kayit["model_cevabi"]
        print(f"Model cevabı: {c['taze']} taze, {c['onbellek']} önbellekten, {c['dustu']} düştü"
              + kural.aile_kirilimi(c))  # fmt: skip
    print(_cagri_notu(kayit["cagri"], kayit["yeniden_denenen"]))
    print(f"{notu}\n\n{rapor.ozet_tablosu(kayit['sayilar'], once.get('sayilar'))}")
    ekler = (
        rapor.esli_tablosu(kayit["isabet"], once.get("isabet")),
        rapor.yok_satiri(kayit["sayilar"]),
        sinav_kosul.tablo(kayit["sayilar"]),
        rapor.katman_tablosu(sorular, olcumler),
        rapor.soru_tablosu(sorular, olcumler),
    )
    print("\n" + "\n\n".join(ek for ek in ekler if ek))  # tablolar arası boş satır
    if ayrinti:
        print(f"\n{BASLIK}\n|---|---|---|---|---|---|")
        print(
            "\n".join(
                f"| {o['no']} {o['kip']}: " + " | ".join(map(hucre, o["satir"])) + " |"
                for o in olcumler
            )
        )


def _oku(yol: Path) -> tuple[str, list[kural.Soru]]:
    """(içerik karması, sorular): göreli yol bir kez çalışma dizinine göre çözülür, dosya bir kez
    okunur (karma ve içerik aynı bayttan). Okunamayan, biçim dışı ya da boş dosya ileti metin
    taşımadan çıkar."""
    yol = (Path.cwd() / yol.expanduser()).resolve()
    try:
        bayt = yol.read_bytes()
    except OSError as hata:
        raise SystemExit("once-var-mi --sinav: sınav dosyası okunamadı") from hata
    try:  # TOML ve UTF-8 hatası da ValueError; ileti metin taşımaz
        return hashlib.sha256(bayt).hexdigest()[:16], _amaclar(kural.sorular(toml_coz(bayt)))
    except ValueError as hata:
        raise SystemExit(f"once-var-mi --sinav: dosya biçim dışı: {temizle(hata)}") from hata


def _amaclar(sorular: list[kural.Soru]) -> list[kural.Soru]:
    """Kâhin kolunun insan yazımı amacı (`amac`) çağıranın amacı gibi şemayla denetlenir; biçim
    dışıysa yerine kısa neden yazılır: o soru kâhin kolunda ölçülemez, sınav sürer."""
    for s in sorular:
        if s.get("amac") is not None:
            try:
                s["amac"] = kamac.girdi_coz(s["amac"])
            except (TypeError, ValueError) as hata:
                s["amac"] = f"amaç biçim dışı ({type(hata).__name__})"
    return sorular


def _kipler(sorular: list[kural.Soru], ayar_: Ayar) -> list[str]:
    kahin = any(s.get("amac") is not None for s in sorular)
    return kural.kipler(ayar_.model, kahin, os.environ.get("LONCA_SINAV_WEB") == "1")


def olc(sorular: list[kural.Soru], olcer: Olcer, kipler: list[str]) -> tuple[list, int]:
    """Her soru × kip ölçümü ve yeniden denenen ölçüm sayısı: ölçülemeyen ölçümün metni unutulup
    (`Olcer.unut`) bir kez yeniden ölçülür."""

    def olc1(s: kural.Soru, k: str) -> kural.Olcum:
        return kural.olcum(s, k, olcer.sonuc(k, s[kural.tur(k)], s.get("amac")))

    olcumler = [olc1(s, k) for s in sorular for k in kipler if kural.uygun(s, k)]
    soru = {s["no"]: s for s in sorular}
    eksik = [i for i, o in enumerate(olcumler) if o["durum"] == "olculemedi"]
    for i in eksik:
        olcer.unut(soru[olcumler[i]["no"]][kural.tur(olcumler[i]["kip"])])
    for i in eksik:
        olcumler[i] = olc1(soru[olcumler[i]["no"]], olcumler[i]["kip"])
    return olcumler, len(eksik)


def _kosullar(ayar_: Ayar) -> dict[str, Any]:
    """Deney koşulları: eşleşmeyen iki koşu karşılaştırılmaz (`kurallar/sinav.KOSUL`)."""
    return {
        "model": ayar_.model,
        "onbellek": ayar_.onbellek,
        "modelsiz_ortam": bool(os.environ.get("LONCA_MODELSIZ")),
        "kol": ayar_.kol,
        "katalog": dosya_imzasi(kc.katalog_yolu()),
        "taze": dosya_imzasi(kc.taze_yolu()),  # küçük araç kanalının taze katalogu (t12)
        "ihtiyac": dosya_imzasi(ki.ihtiyac_yolu()),
        "dizin": dosya_imzasi(kd.dizin_yolu()) if kd.acik() else "kapalı",
        "kanal": "yalnız dizin" if ayar_.dizin else "ürün",
        "deney": {a: d for a, d in sorted(os.environ.items()) if a in DENEY} or None,
    }


def dosya_imzasi(yol: Path) -> dict[str, str] | str:
    """Veri dosyasının değişiklik tarihi ve içerik karması (ilk 16 hane); yoksa "yok"."""
    try:
        karma = hashlib.sha256()
        with yol.open("rb") as dosya:
            while parca := dosya.read(1 << 20):
                karma.update(parca)
        tarih = datetime.fromtimestamp(yol.stat().st_mtime, UTC).date().isoformat()
    except OSError:
        return "yok"
    return {"tarih": tarih, "karma": karma.hexdigest()[:16]}


def _cagri_notu(cagri: dict[str, Any], yeniden: int) -> str:
    satir = f"Çağrı: {cagri['https']} HTTPS, {cagri['surec']} GitHub CLI, {cagri['model']} model"
    if (gh := cagri.get("github_onbellek")) is not None:
        yazilamadi = f", {gh['yazilamadi']} diske yazılamadı" if gh["yazilamadi"] else ""
        satir += f" · GitHub önbelleği: açık ({gh['disk']} diskten, {gh['ag']} ağdan{yazilamadi})"
    else:
        satir += " · GitHub önbelleği: kapalı"
    return satir + f" · ölçülemeyip yeniden denenen: {yeniden}"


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
