"""Modül budama: yalnız gereken üst düzey adları (ve onların aynı modüldeki bağımlılıklarını) tutar,
gerisini satır aralığıyla siler (yorum ve biçim korunur; `ast.unparse` yok). İçe almalardan yalnız
kalan kodun kullandığı adlar kalır. Modüller arası kapanış `kapanis`: tutulan bir içe alma başka bir
budanan modülden ad istiyorsa o ad oranın kökü olur."""

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

KIMLIK = re.compile(r"[A-Za-z_]\w*")


@dataclass
class Ayar:
    """Bir modülün budaması: `kok` (tutulacak adlar; boşsa yalnız `sil` uygulanır), `sil`
    (doğrudan silinecek üst düzey adlar), `yontem_sil` (sınıf → silinecek yöntemler)."""

    kok: set[str] = field(default_factory=set)
    sil: set[str] = field(default_factory=set)
    yontem_sil: dict[str, set[str]] = field(default_factory=dict)


def _tanimlar(d: ast.stmt) -> set[str]:
    if isinstance(d, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return {d.name}
    if isinstance(d, ast.Assign):
        return {n.id for h in d.targets for n in ast.walk(h) if isinstance(n, ast.Name)}
    if isinstance(d, ast.AnnAssign) and isinstance(d.target, ast.Name):
        return {d.target.id}
    if isinstance(d, ast.Import | ast.ImportFrom):
        return {(a.asname or a.name).split(".")[0] for a in d.names}
    return set()


def _atiflar(d: ast.AST, atla: set[ast.AST]) -> set[str]:
    """Düğümdeki ad atıfları; dizgi tip açıklamalarındaki adlar da (`"Ortam | None"`)."""
    adlar: set[str] = set()
    yigin = [d]
    while yigin:
        n = yigin.pop()
        if n in atla:
            continue
        if isinstance(n, ast.Name):
            adlar.add(n.id)
        aciklama = getattr(n, "annotation", None) or getattr(n, "returns", None)
        if isinstance(aciklama, ast.Constant) and isinstance(aciklama.value, str):
            adlar |= set(KIMLIK.findall(aciklama.value))
        yigin.extend(ast.iter_child_nodes(n))
    return adlar


def _ana_blok(d: ast.stmt) -> bool:
    return isinstance(d, ast.If) and "__main__" in ast.dump(d.test)


def _silinen_yontemler(govde: list[ast.stmt], ayar: Ayar) -> dict[ast.stmt, list[ast.stmt]]:
    sinif = {d: d.body for d in govde if isinstance(d, ast.ClassDef) and d.name in ayar.yontem_sil}
    return {
        d: [y for y in body if _tanimlar(y) & ayar.yontem_sil[d.name]]  # type: ignore[attr-defined]
        for d, body in sinif.items()
    }


def _tutulanlar(govde: list[ast.stmt], ayar: Ayar, silinen: set[ast.AST]) -> set[ast.stmt]:
    """Köklerden aynı modül içi kapanış; kök yoksa `sil` dışında her şey."""
    tanim = [d for d in govde if not isinstance(d, ast.Import | ast.ImportFrom)]
    if not ayar.kok:
        return {d for d in tanim if not (_tanimlar(d) & ayar.sil)}
    tutulan = {d for d in tanim if not _tanimlar(d) and not _ana_blok(d)}  # docstring, çağrılar
    eksik = ayar.kok - {a for d in tanim for a in _tanimlar(d)} - {
        a for d in govde for a in _tanimlar(d)
    }
    if eksik:
        raise SystemExit(f"budama: kök bulunamadı: {sorted(eksik)}")
    gerek, bakilan = set(ayar.kok), set()
    while gerek - bakilan:
        ad = (gerek - bakilan).pop()
        bakilan.add(ad)
        for d in tanim:
            if ad in _tanimlar(d) and d not in tutulan:
                tutulan.add(d)
                gerek |= _atiflar(d, silinen)
    for d in list(tutulan):
        gerek |= _atiflar(d, silinen)
    return tutulan


def _bas(d: ast.stmt, satirlar: list[str]) -> int:
    """Silinecek aralığın ilk satırı (1 tabanlı): bezeyiciler ve hemen üstündeki yorumlar dahil."""
    bas = min([d.lineno, *(b.lineno for b in getattr(d, "decorator_list", []))])
    while bas > 1 and satirlar[bas - 2].lstrip().startswith("#"):
        bas -= 1
    return bas


def _ice_alma(d: ast.Import | ast.ImportFrom, kullanilan: set[str]) -> str | None:
    """İçe almanın yalnız kullanılan adlarla yeni metni; hiçbiri kullanılmıyorsa None."""
    kalan = [a for a in d.names if (a.asname or a.name).split(".")[0] in kullanilan]
    if not kalan:
        return None
    if len(kalan) == len(d.names):
        return ""  # olduğu gibi
    adlar = ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in kalan)
    if isinstance(d, ast.Import):
        return f"import {adlar}"
    return f"from {'.' * d.level}{d.module or ''} import {adlar}"


def buda(metin: str, ayar: Ayar) -> tuple[str, dict[str, set[str]]]:
    """Budanmış metin ve tutulan içe almaların istediği adlar ({modül: adlar})."""
    agac = ast.parse(metin)
    govde, satirlar = agac.body, metin.splitlines(keepends=True)
    yontemler = _silinen_yontemler(govde, ayar)
    silinen: set[ast.AST] = {y for ys in yontemler.values() for y in ys}
    tutulan = _tutulanlar(govde, ayar, silinen)
    kullanilan = set(ayar.kok) | {a for d in tutulan for a in _atiflar(d, silinen)}
    degis: list[tuple[int, int, str]] = []  # (ilk, son, yeni metin) satır aralıkları
    istenen: dict[str, set[str]] = {}
    for d in govde:
        if isinstance(d, ast.Import | ast.ImportFrom):
            yeni = _ice_alma(d, kullanilan)
            if yeni is None:
                degis.append((_bas(d, satirlar), d.end_lineno or d.lineno, ""))
                continue
            if yeni:
                degis.append((d.lineno, d.end_lineno or d.lineno, yeni + "\n"))
            if isinstance(d, ast.ImportFrom) and d.module:
                ad = {a.name for a in d.names if (a.asname or a.name) in kullanilan}
                istenen.setdefault(d.module, set()).update(ad)
        elif d not in tutulan:
            degis.append((_bas(d, satirlar), d.end_lineno or d.lineno, ""))
        elif d in yontemler:
            degis += [(_bas(y, satirlar), y.end_lineno or y.lineno, "") for y in yontemler[d]]
    for ilk, son, yeni in sorted(degis, reverse=True):
        satirlar[ilk - 1 : son] = [yeni] if yeni else []
    return "".join(satirlar), istenen


def kapanis(kok_dizin: Path, ayarlar: dict[str, Ayar], paket_kok: str) -> None:
    """Budanacak dosyaları ({göreli yol: Ayar}) modüller arası kapanışla sabit noktaya dek budar.
    `paket_kok`: dosya yolunu modül adına çeviren önek (ör. `src`)."""
    asil = {yol: (kok_dizin / yol).read_text(encoding="utf-8") for yol in ayarlar}
    modul = {
        yol.removeprefix(paket_kok + "/").removesuffix(".py").replace("/", "."): yol
        for yol in ayarlar
    }
    while True:
        ek: dict[str, set[str]] = {}
        for yol, ayar in ayarlar.items():
            _, istenen = buda(asil[yol], ayar)
            for m, adlar in istenen.items():
                hedef = modul.get(m)
                if hedef and ayarlar[hedef].kok and adlar - ayarlar[hedef].kok:
                    ek.setdefault(hedef, set()).update(adlar)
        if not ek:
            break
        for hedef, adlar in ek.items():
            ayarlar[hedef].kok |= adlar
    for yol, ayar in ayarlar.items():
        (kok_dizin / yol).write_text(buda(asil[yol], ayar)[0], encoding="utf-8")
