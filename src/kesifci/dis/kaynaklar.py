"""Kaynak veri tabanı (`omurga/kaynaklar.toml`; I-361): yükleme, şema denetimi, kayıt eşleme ve
bakım vadesi. Alan, tür ve izinli değerler `omurga/sema/kaynaklar.json`'da (I-375); burada yalnız
şemanın söyleyemediği çapraz kurallar (yineleme, repo içi dosya, awesome için GitHub adresi).
`uv run python -m omurga kaynak vade [--bugun YYYY-AA-GG] [--alan BIRIM]`: bakış sıklığı dolan
kayıtları listeler (keşif işinin girdisi); kendi yazdığımız parçalar (`[[yazilan]]`, I-366) da
"daha iyisi çıktı mı" diye listelenir (omurga kolunun işidir)."""

import argparse
import ast
import datetime as dt
import json
import re
import urllib.parse
from collections.abc import Iterator
from pathlib import Path

from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.sema import denetleyici
from omurga.baglayicilar.surec import KOK

YOL = "omurga/kaynaklar.toml"
SEMA = json.loads((KOK / "omurga/sema/kaynaklar.json").read_text(encoding="utf-8"))
BIRIMLER = SEMA["$defs"]["birim"]["enum"]
SIKLIK = {"haftalik": 7, "aylik": 30, "ceyreklik": 91, "yok": None}
TABLOLAR = ("kaynak", "elenen", "yazilan")
GITHUB_REPO = re.compile(r"https://github\.com/((?!.*\.\.)[\w.-]+/[\w.-]+?)(?:\.git)?/?")
DEPO_ADI = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")  # `..` ve tek `.` kesimi yok
GITHUB_HOSTLARI = frozenset({"github.com", "www.github.com"})
SEMA_YOLU = re.compile(r"(kaynak|elenen|yazilan)/(\d+)/?(.*)")
# kayıt isteyen kod: her Python ve PowerShell dosyası, iş akışı ve eylem, launchd işi
KOD = re.compile(r".*\.(pyw?|ps1)|\.github/.*\.ya?ml|host/.*\.plist")
ATLANAN = ("arastirma", "__pycache__")  # tarihsel arşiv (ruff da dışlar), derleme önbelleği
GORUNUR = (".github", ".claude")  # taranan gizli dizinler (.git, .venv, önbellekler taranmaz)


def yukle() -> dict:
    """Kaynak veri tabanını (kaynaklar.toml) okur."""
    return toml_oku(YOL)


def _referans_var(yol: str) -> bool:
    hedef = (KOK / yol).resolve()
    return not yol.startswith("/") and hedef.is_relative_to(KOK) and hedef.is_file()


def _birimler(k: dict) -> list[str]:
    return k["alan"] if isinstance(k["alan"], list) else [k["alan"]]


def _onek(tablo: str, kayit: object) -> str:
    ad = kayit.get("ad", "?") if isinstance(kayit, dict) else "?"
    return ad if tablo == "kaynak" else f"{tablo} {ad}"


def _sema_sorunlari(veri: dict) -> list[str]:
    """Şema hatası `kaynak/3/durum: ileti` → `<ad>: durum: ileti` (elenen ve yazılanda önekli)."""
    hatalar = []
    for hata in denetleyici("kaynaklar")(veri):
        yol, ileti = hata.split(": ", 1)
        if not (m := SEMA_YOLU.fullmatch(yol)):
            hatalar.append(hata)
            continue
        tablo, sira, alan = m.groups()
        hatalar.append(f"{_onek(tablo, veri[tablo][int(sira)])}: {alan or '.'}: {ileti}")
    return hatalar


def yerel_gun() -> dt.date:
    """Yerel gün (saat dilimi açık)."""
    return dt.datetime.now().astimezone().date()


def _simdi() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def en_ileri_gun() -> dt.date:
    """Dünyanın herhangi bir yerinde bugün olan en ileri gün (UTC+14): saat dilimi farkı yüzünden
    başka yerde yazılmış bugünkü kayıt reddedilmesin."""
    return _simdi().astimezone(dt.timezone(dt.timedelta(hours=14))).date()


def _ileride(metin: object) -> bool:
    """Geçerli bir gün ve her yerde bugünden ileri (`en_ileri_gun`): bakış gelecekte yapılmış
    olamaz (dönemsel bakıştan kaçış: `son_bakis = 2099-12-31` kaydı hiç vadeye düşmezdi)."""
    if not isinstance(metin, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", metin) or _gun_yok(metin):
        return False
    return dt.date.fromisoformat(metin) > en_ileri_gun()


def _gun_yok(metin: object) -> bool:
    """Şema biçimi YYYY-AA-GG sınar; takvimde olmayan gün (2026-02-30) burada yakalanır."""
    if not (isinstance(metin, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", metin)):
        return False  # boş ya da biçim dışı: şema söyler
    try:
        dt.date.fromisoformat(metin)
    except ValueError:
        return True
    return False


def _kayit_sorunlari(onek: str, k: dict) -> list[str]:
    """Tek kaydın şemanın söyleyemediği sorunları: dosya yolu, gerçek gün, bugünden ileri son bakış,
    awesome adresi."""
    s = [
        f"{onek}: {a} repo içinde bir dosya olmalı: {k[a]}"
        for a in ("referans", "yol")
        if isinstance(k.get(a), str) and k[a] and not _referans_var(k[a])
    ]
    s += [f"{onek}: {a} takvimde olmayan gün" for a in ("son_bakis", "tarih") if _gun_yok(k.get(a))]
    if _ileride(k.get("son_bakis")):
        s.append(f"{onek}: son_bakis bugünden ileri")
    if k.get("tarama") == "awesome" and not repo_adi(str(k.get("url", ""))):
        s.append(f"{onek}: awesome taraması GitHub repo url'si ister")
    return s


def _capraz_sorunlar(veri: dict) -> list[str]:
    """Şemanın söyleyemediği: kayıt başına sorunlar ve ad ya da adres tekil."""
    hatalar: list[str] = []
    gorulen: set[str] = set()
    kayitlar = [(t, k) for t in TABLOLAR for k in veri.get(t, []) if isinstance(k, dict)]
    for tablo, k in kayitlar:
        hatalar += _kayit_sorunlari(_onek(tablo, k), k)
        anahtarlar = {str(k.get("ad", "")).lower(), anahtar(str(k.get("url", "")))} - {""}
        hatalar += [f"yineleniyor: {a}" for a in sorted(anahtarlar & gorulen)]
        gorulen |= anahtarlar
    return hatalar


def sorunlar(veri: dict) -> list[str]:
    """Bütün veri tabanının sorunları ("ad: sorun"); boşsa geçer."""
    return _sema_sorunlari(veri) + _capraz_sorunlar(veri)


def _sinar_mi(d: ast.AST) -> bool:
    """`assert` ya da `pytest.raises` (çağrı adı `raises`)."""
    if isinstance(d, ast.Call):
        return getattr(d.func, "attr", getattr(d.func, "id", None)) == "raises"
    return isinstance(d, ast.Assert)


def _gercek_test_var(agac: ast.AST) -> bool:
    """En az bir `test_` işlevi sınar: `def test_` geçen metin yetmez (dizgede, boş gövde)."""
    return any(
        isinstance(d, ast.FunctionDef | ast.AsyncFunctionDef)
        and d.name.startswith("test_")
        and any(_sinar_mi(i) for i in ast.walk(d))
        for d in ast.walk(agac)
    )


def _muaf(yol: Path, metin: str) -> bool:
    """Kayıt istemeyen: gerçek test taşıyan `test_*.py` ve yalnız belgeli `__init__.py`
    (`conftest.py` ve gerçek test içermeyen `test_*.py` destek kodudur, kayıt ister)."""
    if yol.name == "__init__.py":
        agac = ast.parse(metin)
        return len(agac.body) == (ast.get_docstring(agac) is not None)  # boş ya da yalnız belge
    test_adi = yol.name.startswith("test_") and yol.suffix == ".py"
    return test_adi and _gercek_test_var(ast.parse(metin))


def _dosyalar(kok: Path) -> Iterator[Path]:
    for dizin, altlar, adlar in kok.walk():
        altlar[:] = [a for a in altlar if a not in ATLANAN and (a in GORUNUR or a[0] != ".")]
        yield from ((dizin / a).relative_to(kok) for a in adlar)


def uretim_modulleri(kok: Path = KOK) -> set[str]:
    """Önce-var-mı kanıtı (`[[yazilan]]`; neden ve aranan şemada zorunlu) isteyen her kod dosyası
    (`KOD`), `_muaf` olanlar hariç."""
    return {
        y.as_posix()
        for y in _dosyalar(kok)
        if KOD.fullmatch(y.as_posix()) and not _muaf(y, (kok / y).read_text(encoding="utf-8"))
    }


def kayitsiz_moduller(veri: dict) -> list[str]:
    """`[[yazilan]]` kaydı olmayan üretim modülleri ("yol: sorun"); boşsa geçer."""
    yazilan = {k.get("yol") for k in veri.get("yazilan", []) if isinstance(k, dict)}
    return [f"{m}: [[yazilan]] kaydı yok" for m in sorted(uretim_modulleri() - yazilan)]


def anahtar(url: str) -> str:
    """Eşleme ve yineleme anahtarı: GitHub reposu için `sahip/ad` (küçük harf, `.git` ve son `/`
    yok), öteki için url."""
    repo = repo_adi(url)
    return repo.lower() if repo else url.lower().rstrip("/")


def repo_adi(url: str) -> str | None:
    """GitHub repo adresinden `sahip/ad` adını verir; GitHub değilse None."""
    m = GITHUB_REPO.fullmatch(url)
    return m.group(1) if m else None


def github_deposu(adres: object) -> str | None:
    """Adresteki GitHub deposu `sahip/ad` (harfler korunur) ya da None. Host `urllib.parse` ile
    denetlenir: yalnız github.com (www.); `notgithub.com/…` ya da başka hostun yolundaki
    `github.com/…` değil. https, git+https, git://, ssh://, `git@github.com:sahip/ad` ve şemasız
    `github.com/sahip/ad`; `.git` eki düşer, `..` taşıyan ad reddedilir."""
    if not isinstance(adres, str):
        return None
    metin = adres.strip()
    if metin.startswith("git@github.com:"):
        metin = "ssh://git@github.com/" + metin.removeprefix("git@github.com:")
    elif "://" not in metin:
        metin = f"https://{metin}"
    try:
        parca = urllib.parse.urlsplit(metin)
        host = parca.hostname
    except ValueError:
        return None
    sahip, _, kalan = parca.path.lstrip("/").partition("/")
    ad = f"{sahip}/{kalan.split('/')[0].removesuffix('.git')}"
    return ad if host in GITHUB_HOSTLARI and DEPO_ADI.fullmatch(ad) else None


def kayit_durumu(veri: dict) -> dict[str, str]:
    """{anahtar: "kayıtta: <durum>" | "elendi: <neden>"} (GitHub reposu ve öteki adresler);
    once-var-mi adayları buna göre işaretler."""
    durum = {anahtar(k["url"]): f"kayıtta: {k['durum']}" for k in veri.get("kaynak", [])}
    durum |= {
        anahtar(e["url"]): f"elendi: {e['neden']}" for e in veri.get("elenen", []) if e["url"]
    }
    durum |= {e["ad"].lower(): f"elendi: {e['neden']}" for e in veri.get("elenen", [])}
    return durum


def vadesi_gelenler(veri: dict, bugun: dt.date, alan: str | None = None) -> list[dict]:
    """Bakış sıklığı dolan (ya da hiç bakılmamış) kayıtlar; en eski önce. `alan` verilmişse yalnız
    birimlerinde o alan ya da "genel" olanlar kalır. Kendi yazdığımız parçalar (`yazilan`)
    omurganındır: `alan` boş ya da omurga iken eklenir."""
    adaylar = [
        k for k in veri.get("kaynak", []) if alan is None or {alan, "genel"} & set(_birimler(k))
    ]
    if alan in (None, "omurga"):
        adaylar += veri.get("yazilan", [])
    gelen = []
    for k in adaylar:
        gun = SIKLIK.get(k["bakis_sikligi"])
        son = dt.date.fromisoformat(k["son_bakis"]) if k["son_bakis"] else dt.date.min
        son = dt.date.min if son > bugun else son  # ileri tarihli bakış hiç yapılmamış sayılır
        if gun is not None and (bugun - son).days >= gun:
            gelen.append((son, k))
    return [k for _, k in sorted(gelen, key=lambda g: g[0])]


def main(argv: list[str] | None = None) -> None:
    """Komut satırı girişi: `omurga kaynak`."""
    ayr = argparse.ArgumentParser(prog="omurga kaynak", description="Kaynak veri tabanı")
    ayr.add_argument("eylem", choices=["vade", "denetle"])
    # yerel gün, saat dilimi açık
    ayr.add_argument("--bugun", type=dt.date.fromisoformat, default=yerel_gun())
    ayr.add_argument("--alan", choices=sorted(BIRIMLER), default=None)
    arg = ayr.parse_args(argv)
    veri = yukle()
    if arg.eylem == "denetle":
        hatalar = sorunlar(veri) + kayitsiz_moduller(veri)
        print(
            "\n".join(hatalar)
            or f"kaynaklar: {len(veri['kaynak'])} kayıt, {len(veri.get('elenen', []))} elenen, "
            f"{len(veri.get('yazilan', []))} yazılan, sorun yok"
        )
        raise SystemExit(1 if hatalar else 0)
    for k in vadesi_gelenler(veri, arg.bugun, arg.alan):
        nerede = (
            k.get("url")
            or f"yazılan ({k['yol'] or 'yazılıyor'}): uv run python -m omurga once-var-mi "
            f"--yazilan {k['ad']}"
        )
        print(f"{k['ad']}\t{k['bakis_sikligi']}\tson bakış {k['son_bakis'] or 'hiç'}\t{nerede}")
