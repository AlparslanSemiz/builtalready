"""Taşımanın üretim parçaları: Lonca TOML'larından tablo süzme, işlev yaması, `kit/` kopyası (şablon
yerleri Lonca'nın `pyproject.toml`'undan dolar) ve son doğrulama."""

import ast
import io
import json
import re
import shutil
import subprocess
import tokenize
import tomllib
from collections.abc import Callable
from pathlib import Path

BASLIK = re.compile(r"^\[\[?([\w.-]+)\]\]?\s*(#.*)?$")


def _bloklar(metin: str) -> list[tuple[str, str]]:
    """TOML'u (başlık, blok metni) parçalarına böler; bloğun üstündeki yorumlar o bloğa aittir."""
    satirlar, bloklar, bas, ad = metin.splitlines(keepends=True), [], 0, ""
    for i, satir in enumerate(satirlar):
        if m := BASLIK.match(satir):
            ust = i
            while ust > bas and satirlar[ust - 1].lstrip().startswith("#"):
                ust -= 1
            bloklar.append((ad, "".join(satirlar[bas:ust])))
            bas, ad = ust, m.group(1)
    bloklar.append((ad, "".join(satirlar[bas:])))
    return bloklar


def toml_suz(metin: str, kural: dict) -> str:
    """`tablolar` (ve alt tabloları) ya da `dizi` + `desen` (blokta aranan regex) kuralıyla blok
    seçer."""
    if "tablolar" in kural:
        onek = tuple(kural["tablolar"])
        secilen = [b for ad, b in _bloklar(metin) if ad in onek or ad.startswith(tuple(f"{t}." for t in onek))]
    else:
        desen = re.compile(kural["desen"], re.M)
        secilen = [b for ad, b in _bloklar(metin) if ad == kural["dizi"] and desen.search(b)]
    govde = "\n".join(b.strip("\n") + "\n" for b in secilen)
    sonuc = (kural.get("baslik", "") + "\n\n" if kural.get("baslik") else "") + govde
    tomllib.loads(sonuc)  # bozuk çıktı betiği durdurur
    return sonuc


def toml_uret(kok: Path, kurallar: list[dict], oku: Callable[[str], str]) -> None:
    """Her `[[uret]]` kuralı için Lonca dosyasından süzülmüş TOML yazar."""
    for kural in kurallar:
        hedef = kok / kural["hedef"]
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_text(toml_suz(oku(kural["kaynak"]), kural), encoding="utf-8")


def tanimi_degistir(metin: str, ad: str, yeni: str) -> str:
    """Üst düzey `ad` tanımını (bezeyicileriyle) `yeni` metinle değiştirir; yoksa durur."""
    for d in ast.parse(metin).body:
        if isinstance(d, ast.FunctionDef | ast.ClassDef) and d.name == ad:
            satirlar = metin.splitlines(keepends=True)
            bas = min([d.lineno, *(b.lineno for b in d.decorator_list)])
            satirlar[bas - 1 : d.end_lineno] = [yeni.strip("\n") + "\n"]
            return "".join(satirlar)
    raise SystemExit(f"tasi: yamalanacak tanım yok: {ad}")


def _katmanlar(lonca: Path, ref: str) -> str:
    """Lonca'nın Keşifçi iç katman sözleşmesi (`omurga.kesif iç sırası`) kesifci adlarıyla."""
    veri = tomllib.loads(_git_show(lonca, ref, "pyproject.toml"))
    for s in veri["tool"]["importlinter"]["contracts"]:
        if s.get("containers") == ["omurga.kesif"]:
            return json.dumps([*s["layers"], "dis"], ensure_ascii=False, indent=4)
    raise SystemExit("tasi: Lonca pyproject'te Keşifçi katman sözleşmesi yok")


def _git_show(lonca: Path, ref: str, yol: str) -> str:
    return subprocess.run(
        ["git", "show", f"{ref}:{yol}"], cwd=lonca, check=True, capture_output=True, text=True
    ).stdout


def kit_kopyala(kit: Path, kok: Path, lonca: Path, ref: str) -> None:
    """`kit/` ağacını hedefe kopyalar; `.sablon` uzantılı dosyada `{{KATMANLAR}}` doldurulur."""
    for p in sorted(kit.rglob("*")):
        if p.is_dir() or "__pycache__" in p.parts:
            continue
        hedef = kok / p.relative_to(kit)
        if hedef.suffix == ".py" and hedef.exists() and hedef.name != "__main__.py":
            raise SystemExit(f"kit dosyası taşınan kodu ezerdi: {hedef.relative_to(kok)}; adını değiştir")
        hedef.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".sablon":
            metin = p.read_text(encoding="utf-8").replace("{{KATMANLAR}}", _katmanlar(lonca, ref))
            hedef.with_suffix("").write_text(metin, encoding="utf-8")
        else:
            shutil.copyfile(p, hedef)


def kendini_kopyala(kaynak: Path, hedef: Path) -> None:
    """Taşıma tarifini ve betiklerini kayıt için hedefe koyar (lint dışı; `kit/` hariç)."""
    hedef.mkdir(exist_ok=True)
    for ad in ("tasi.py", "budama.py", "uretim.py", "kopru.py", "tasima.toml"):
        shutil.copyfile(kaynak / ad, hedef / ad)


def dogrula(kok: Path) -> None:
    """Test, lint, biçim, tip ve sınır sözleşmesi; biri kırmızıysa durur."""
    uv = ["uv", "run", "--directory", str(kok), "--frozen", "--quiet"]
    for komut in (["pytest", "-q", "-p", "no:cacheprovider"], ["ruff", "check", "."],
                  ["ruff", "format", "--check", "."], ["basedpyright"], ["lint-imports"]):  # fmt: skip
        subprocess.run([*uv, *komut], check=True)
    dosyalar = subprocess.run(["git", "ls-files", "src/*.py", "conftest.py"], cwd=kok, check=True,
                              capture_output=True, text=True).stdout.split()  # fmt: skip
    test = [d for d in dosyalar if "/test_" in d]
    for liste, tavan in ((sorted(set(dosyalar) - set(test)), 300), (test, 400)):
        pylint = ["pylint", "--rcfile", "pyproject.toml", f"--max-module-lines={tavan}"]
        subprocess.run([*uv, *pylint, *liste], check=True, cwd=kok)


def _cok_satirli_dizgiler(metin: str) -> list[tuple[int, int]]:
    """Üç tırnaklı dizgilerin (docstring) 1 tabanlı (ilk, son) satırları."""
    okuyucu = io.StringIO(metin).readline
    return [
        (t.start[0], t.end[0])
        for t in tokenize.generate_tokens(okuyucu)
        if t.type == tokenize.STRING and t.string.startswith('"""')
    ]


def _girinti(satir: str) -> str:
    return satir[: len(satir) - len(satir.lstrip())]


def _doldur(satirlar: list[str], i: int, son: int, sinir: int) -> int:
    """`i`'den paragraf sonuna (boş ya da `-` ile başlayan satıra, dizgi sonuna dek) sözcükleri
    yeniden doldurur; eklenen satır sayısını döner. Devam girintisi `i+1`'inki, yoksa `i`'ninki."""
    bitis = i
    while bitis < son and satirlar[bitis + 1].strip() and satirlar[bitis + 1].lstrip()[:1] != "-":
        bitis += 1
    girinti = _girinti(satirlar[i + 1] if bitis > i else satirlar[i])
    sozcukler = " ".join(s.strip() for s in satirlar[i : bitis + 1]).split(" ")
    yeni, satir = [], _girinti(satirlar[i])
    for soz in sozcukler:
        aday = f"{satir} {soz}" if satir.strip() else satir + soz
        if len(aday) > sinir and satir.strip():
            yeni.append(satir)
            satir = girinti + soz
        else:
            satir = aday
    yeni.append(satir)
    satirlar[i : bitis + 1] = yeni
    return len(yeni) - (bitis - i + 1)


def sar(metin: str, sinir: int = 100) -> str:
    """Dönüşümle uzayan docstring satırlarını sınıra çeker: taşan satırdan paragraf sonuna dek
    sözcükler yeniden doldurulur; kod satırına dokunmaz (onu `ruff format` biçimler)."""
    satirlar = metin.split("\n")
    for ilk, son in reversed(_cok_satirli_dizgiler(metin)):
        i, son = ilk - 1, son - 1
        while i <= son:
            if len(satirlar[i]) > sinir and " " in satirlar[i].strip():
                son += _doldur(satirlar, i, son, sinir)
            i += 1
    return "\n".join(satirlar)


def hepsini_sar(kok: Path) -> None:
    """`src/` ve kökteki bütün Python dosyalarına `sar`."""
    for p in sorted([*kok.glob("src/**/*.py"), *kok.glob("*.py")]):
        metin = p.read_text(encoding="utf-8")
        if (yeni := sar(metin)) != metin:
            p.write_text(yeni, encoding="utf-8")
