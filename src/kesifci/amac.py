"""Amaç belirtimi (tur 10 T1, T2; kurallar `kurallar/amac.py`, şema `kesif_amac`): modelin tek
çağrısına giden istem ve çağıranın amacı. Hakemle birlikte açılır
(`acik`; `KESIF_HAKEMLI=1`, 0 kapatır) ya da çağıran amaç verince (`--amac`,
`--kisit`, `--haric`, `--bicim`, `--ihtiyac-json <dosya|->`; sınavın kâhin kolu aynı yoldan).
Kapalıyken model eski istemle sorulur. Çağıranın amacı şemayla denetlenir; biçim dışıysa komut
satırı hatası (çıkış 2). Araç soru sorup beklemez."""

import argparse
import json
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kesifci import katalog as kc
from kesifci._dis import Taranamadi, json_oku, sema
from kesifci.kurallar import amac as kam
from kesifci.kurallar import kosul

SURUM = "3"  # istem değişince artar (model önbelleği anahtarı)
ISTEM = (
    "For the software need below (it may be Turkish or English; write every field in English), "
    "return ONLY a JSON object (no prose, no code fence) with: "
    '"is": only the core job as a short phrase (what kind of tool it is, e.g. "uptime '
    'monitoring"), WITHOUT the conditions: every condition goes to must or must_not, never here; '
    '"bicim": {"deger": one of cli, kutuphane (library), servis (service/server), eylem (CI '
    'action), uygulama (end-user app), fark_etmez (not stated), "kaynak"}; '
    '"dil" and "ortam": {"deger": required programming language / runtime or platform, empty if '
    'none, "kaynak"} (ortam is what the tool itself must run on, e.g. "Linux", not where the user '
    'happens to use it: "in CI", "on my laptop" and "at home" are not ortam); '
    '"must": [up to 5 {"metin": a required capability beyond the core job, short phrase, as the '
    'tool\'s own documentation would state it, "kaynak"}]; who uses it, how small the team or the '
    "server is, why or where it is used is context, not a capability: leave it out of must (never "
    '"suitable for small teams"); state each requirement once (an exclusion only in must_not, not '
    'also as "without X" in must); '
    '"must_not": [up to 5 {"metin": something the user explicitly excludes, as a phrase that says '
    'what would break the wish, e.g. "requires Docker", "built with Electron", "cloud only", '
    '"kaynak"}]; "anchors": [tools the user wants an alternative to, '
    'GitHub "owner/repo" or name; empty if none]; "queries": [up to 3 short search queries, 2-4 '
    "words each, in the vocabulary a tool's own GitHub description/topics would use; never "
    'mention excluded things, no search qualifiers]; "names": [up to 8 existing open-source '
    'tools that satisfy the need and none of the exclusions, ONLY as GitHub "owner/repo", best '
    'first, not the anchors]. "kaynak" is "girdi" if the need text states it explicitly, '
    '"varsayim" if you inferred it. Do not ask questions; infer and mark as varsayim. Do not '
    "use tools; answer from knowledge.\n\n"
)
ANAHTAR = "KESIF_HAKEMLI"  # 1 açar, 0 kapatır; yoksa `DERINDE`
DERINDE = False
JSON_AZAMI = 64 * 1024  # bayt: `--ihtiyac-json` tavanı


def acik(derin: bool = False) -> bool:
    """Amaç belirtimi ve hakem birlikte açılır: `ANAHTAR` "1" her koşuda açar, "0" kapatır;
    verilmezse derin koşuda `DERINDE` (hakem deneysel: kilitli L1 bir eksikle kaldı, yeni kilitli
    set geçince True olur)."""
    secim = os.environ.get(ANAHTAR)
    return derin and DERINDE if secim not in ("0", "1") else secim == "1"


def istem(sorgu: str, girdi: kam.Amac | None) -> str:
    """Model istemi: ihtiyaç cümlesi ve (varsa) çağıranın sabitlediği amaç (veri olarak)."""
    sabit = ""
    if girdi is not None:
        verilen = {a: girdi[a] for a in girdi if kam.verildi_mi(girdi, a)}
        sabit = f"The caller fixed these fields (keep them): {json.dumps(verilen)}\n\n"
    return f"{ISTEM}{sabit}Need: {sorgu}"


def girdi_coz(veri: object) -> kam.Amac:
    """Çağıranın amacı (kısmi; dize ya da nesne koşullar) → şema biçimi; şemaya uymazsa
    `ValueError` (ileti alan yolu ve kısa neden; nesne değilse `TypeError`)."""
    if not isinstance(veri, dict):
        raise TypeError("amaç bir JSON nesnesi olmalı")
    bilinen = set(kam.bos())
    if fazla := set(veri) - bilinen:  # ad yazılmaz (girdi metni iletiye taşınmaz)
        raise ValueError(f"bilinmeyen alan: {len(fazla)}")
    amac = kam.girdiden(veri)
    for alan, azami in _sinirlar().items():
        if len(amac[alan]) > azami:  # çağıranınki kesilmez: aşan çağıran hatasıdır
            tur = "koşul" if alan in kam.LISTELER else "öğe"
            raise ValueError(f"{alan}: en çok {azami} {tur} ({len(amac[alan])} verildi)")
    if sorunlar := sema.denetleyici("kesif_amac")(amac):
        raise ValueError(f"amaç şemaya uymuyor: {'; '.join(sorunlar)[:200]}")
    return amac


def bayraklar(ayr: argparse.ArgumentParser) -> None:
    """`once-var-mi` ayrıştırıcısına amaç seçenekleri (çağıranın verdiği her koşul "girdi")."""
    ayr.add_argument("--amac", help="yapılacak iş (sorgu verilmezse sorgu da budur)")
    ayr.add_argument("--kisit", action="append", help="olmazsa olmaz koşul (yinelenebilir)")
    ayr.add_argument("--haric", action="append", help="istenmeyen (aramaya girmez; yinelenebilir)")
    ayr.add_argument("--bicim", choices=kam.BICIMLER, help="istenen biçim")
    ayr.add_argument("--ihtiyac-json", help="amaç JSON dosyası ya da '-' (stdin); şema kesif_amac")


def arguman(ayr: argparse.ArgumentParser, arg: argparse.Namespace) -> kam.Amac | None:
    """Komut satırından çağıranın amacı; hiçbiri verilmediyse None. Sorgu verilmediyse iş sorgu
    olur. `--ihtiyac-json` öteki seçeneklerle birlikte verilmez; biçim dışı amaç komut satırı
    hatasıdır (çıkış 2)."""
    tekil = {"is": arg.amac, "must": arg.kisit, "must_not": arg.haric, "bicim": arg.bicim}
    tekil = {a: d for a, d in tekil.items() if d}
    if arg.ihtiyac_json is not None and tekil:
        ayr.error("--ihtiyac-json öteki amaç seçenekleriyle birlikte verilmez")
    try:
        girdi = _json(arg.ihtiyac_json) if arg.ihtiyac_json is not None else tekil or None
        girdi = None if girdi is None else girdi_coz(girdi)
    except (TypeError, ValueError) as hata:
        ayr.error(str(hata))
    if girdi is not None and not (arg.sorgu or arg.yazilan):
        arg.sorgu = girdi["is"] or None
    return girdi


def _json(yol: str) -> dict[str, Any]:
    """`--ihtiyac-json`: yalnız normal dosya ya da stdin; en çok `JSON_AZAMI` bayt (okumadan önce
    boyut, okurken tavan: FIFO, aygıt ve dev dosya okunmaz)."""
    try:
        if yol == "-":
            bayt = sys.stdin.buffer.read(JSON_AZAMI + 1)  # bayt sayılır, harf değil
        else:
            dosya = Path(yol)
            if not stat.S_ISREG((bilgi := dosya.stat()).st_mode) or bilgi.st_size > JSON_AZAMI:
                raise ValueError("--ihtiyac-json normal dosya ve en çok 64 KB olmalı")
            with dosya.open("rb") as okunan:
                bayt = okunan.read(JSON_AZAMI + 1)
        if len(bayt) > JSON_AZAMI:
            raise ValueError("--ihtiyac-json en çok 64 KB olmalı")
        return json_oku(bayt.decode("utf-8"))
    except (OSError, UnicodeDecodeError, Taranamadi) as hata:
        raise ValueError(f"--ihtiyac-json okunamadı ({type(hata).__name__})") from hata


def aranacak(sorgu: str, a: kam.Amac) -> str:
    """Taranacak metin: istenmeyenler ve olumsuz işaretleri ayıklanmış cümle (boşalırsa cümle)."""
    return kosul.dislamasiz(sorgu, kam.dislanan(a)) or sorgu


def yaz(sonuc: dict[str, Any], a: kam.Amac, girdi: kam.Amac | None) -> kam.Amac:
    """Belirtim sonuca (`amac`, `varsayimlar`, `sorgular`); model sorgularından istenmeyen
    sözcükler ayıklanır (`kosul.temiz_sorgular`). Birleşik belirtim şemaya uymazsa modelinki
    atılır, yalnız çağıranınki kalır (o şemaya uymuştur; hata yükselmez, notta yazar).
    Belirtim döner."""
    a["queries"] = kosul.temiz_sorgular(a["queries"], kam.dislanan(a))
    a, dusen = kam.sigdir(a, _sinirlar())  # çağıranınki kesilmez; modelinkiler sondan düşer
    notlar = [f"modelin {dusen} koşulu sınırdan düştü"] if dusen else []
    if sema.denetleyici("kesif_amac")(a):
        a, notlar = kam.birlestir(None, girdi), ["birleşik amaç şemaya uymadı; modelinki atıldı"]
    is_girdi = girdi is not None and kam.verildi_mi(girdi, "is")
    varsayim = kam.varsayimlar(a, is_girdi) + [{"alan": "not", "metin": n} for n in notlar]
    sonuc |= {"amac": a, "varsayimlar": varsayim, "sorgular": a["queries"]}
    return a


def _sinirlar() -> dict[str, int]:
    """Belirtim listelerinin şemadaki tavanı (`kesif_amac`)."""
    ozellik = sema.oku("kesif_amac")["properties"]
    return {a: ozellik[a]["maxItems"] for a in (*kam.LISTELER, "anchors", "queries", "names")}


def modelsiz(
    sorgu: str, tara: Callable[[str], dict[str, Any]], girdi: kam.Amac | None
) -> dict[str, Any]:
    """Model yolu kapalı: çağıranın amacı varsa istenmeyen aramaya girmez, belirtim sonuca."""
    if girdi is None:
        return tara(sorgu)
    sonuc = tara(aranacak(sorgu, girdi)) | {"aranan": sorgu}
    yaz(sonuc, kam.birlestir(None, girdi), girdi)
    return sonuc


def ad_coz(adlar: list[str], kumeler: list[set[str]], gevsek: bool = False) -> list:
    """Ad tahminleri katalogda (`katalog.ad_coz`); `gevsek` (amaç belirtimi: adlar "sahip/ad")
    ise tam eşleşmeyen "sahip/ad" (taşınmış, yanlış sahip) depo adıyla da aranır (ad
    çakışmasında ihtiyaçla örtüşen)."""
    if gevsek:
        adlar = [a if "/" not in a or kc.ad_coz([a]) else a.rsplit("/", 1)[1] for a in adlar]
    return kc.ad_coz(adlar, kumeler)
