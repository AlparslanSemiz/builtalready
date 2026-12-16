"""Keşifçi'yi Lonca'dan geçmişiyle ayrı `kesifci` reposuna taşır (tek komut, tekrar koşulabilir):

    python3 tasima/tasi.py --lonca ~/dev/lonca --hedef ./kesifci [--dogrula]

Adımlar: temiz başlangıç (hedef silinip Lonca'nın `ref`'i getirilir) → yol haritası (`git log
--follow` ile eski adlar) → `git filter-repo` (yalnız haritadaki yollar, yeni yerlerine) → metin
dönüşümleri, işlev yamaları, budama, üretilen TOML'lar, `kit/` dosyaları → biçim → tek taşıma
commit'i (tarih ve yazar sabit: aynı girdi aynı commit). Tarif `tasima.toml`'da. Ağ: yalnız `uv`
paket indirmesi (önbellek `UV_CACHE_DIR`). Hedef dışında hiçbir yere yazmaz."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import budama
import uretim

BURASI = Path(__file__).resolve().parent
ISARET = ".git/kesifci-tasima"  # betiğin kurduğu hedefi tanır (başka dizini silmesin)


def git(*arg: str, cwd: Path, ortam: dict[str, str] | None = None) -> str:
    """git'i koşar, stdout döner; hata çıkışta durur."""
    sonuc = subprocess.run(
        ["git", *arg], cwd=cwd, capture_output=True, text=True, env={**os.environ, **(ortam or {})}
    )
    if sonuc.returncode:
        raise SystemExit(f"tasi: git {' '.join(arg[:3])} düştü: {sonuc.stderr.strip()[:500]}")
    return sonuc.stdout


def temiz_baslat(lonca: Path, hedef: Path, ref: str) -> None:
    """Hedefi siler (yalnız betiğin kurduğuysa ya da boşsa), Lonca'nın `ref`'ini `main` olarak getirir."""
    if hedef.exists():
        if any(hedef.iterdir()) and not (hedef / ISARET).exists():
            raise SystemExit(f"tasi: {hedef} boş değil ve taşıma hedefi değil; silinmedi")
        shutil.rmtree(hedef)
    hedef.mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=hedef)
    git("fetch", "-q", "--no-tags", str(lonca), ref, cwd=hedef)
    git("checkout", "-q", "-B", "main", "FETCH_HEAD", cwd=hedef)
    (hedef / ISARET).write_text("tasima/tasi.py ile kuruldu\n", encoding="utf-8")


def hedef_yolu(yol: str, yollar: dict[str, str]) -> str | None:
    """Lonca yolunun hedefteki yeri (ilk eşleşen önek) ya da None."""
    for onek, yeni in yollar.items():
        if yol.startswith(onek):
            return yeni + yol[len(onek) :]
    return None


def yol_haritasi(repo: Path, yollar: dict[str, str]) -> dict[str, str]:
    """{eski ya da bugünkü yol: hedef yol}: bugünkü her dosyanın `--follow` ile eski adları da."""
    harita: dict[str, str] = {}
    for yol in git("ls-files", cwd=repo).splitlines():
        if (hedef := hedef_yolu(yol, yollar)) is None or "__pycache__" in yol:
            continue
        eski = git("log", "--follow", "--name-only", "--format=", "--", yol, cwd=repo).split()
        for ad in [yol, *eski]:
            harita.setdefault(ad, hedef)
    return harita


def filtrele(repo: Path, harita: dict[str, str]) -> None:
    """Geçmişi yalnız haritadaki yollarla yeniden yazar (`git filter-repo`; kurulu değilse uvx)."""
    sozluk = {a.encode(): h.encode() for a, h in sorted(harita.items())}
    geri = f"return {sozluk!r}.get(filename)"
    arac = ["git", "filter-repo"] if shutil.which("git-filter-repo") else ["uvx", "git-filter-repo"]
    subprocess.run(
        [*arac, "--force", "--quiet", "--filename-callback", geri], cwd=repo, check=True
    )
    git("reset", "-q", "--hard", cwd=repo)


def degistir(kok: Path, kurallar: list[dict]) -> None:
    """Sıralı regex dönüşümleri (`.py`); `en_az`'dan az eşleşen kural betiği durdurur."""
    dosyalar = sorted(p for p in kok.rglob("*.py") if ".git" not in p.parts)
    for kural in kurallar:
        desen, sayi = re.compile(kural["desen"]), 0
        for p in dosyalar:
            if "dosya" in kural and p != kok / kural["dosya"]:
                continue
            metin, n = desen.subn(kural["yeni"], p.read_text(encoding="utf-8"))
            if n:
                p.write_text(metin, encoding="utf-8")
                sayi += n
        if sayi < kural.get("en_az", 0):
            raise SystemExit(f"tasi: '{kural['desen']}' {sayi} kez eşleşti (en az {kural['en_az']})")


def yamala(kok: Path, yamalar: list[dict]) -> None:
    """Üst düzey tanımı verilen metinle değiştirir; `ice_al` satırı ilk içe almanın önüne."""
    for y in yamalar:
        p = kok / y["dosya"]
        metin = uretim.tanimi_degistir(p.read_text(encoding="utf-8"), y["ad"], y["metin"])
        if ek := y.get("ice_al"):
            metin = re.sub(r"^(import |from )", ek + "\n\\1", metin, count=1, flags=re.M)
        p.write_text(metin, encoding="utf-8")


def buda(kok: Path, tarif: dict) -> None:
    """`[budama]` ayarlarıyla dosyaları budar (modüller arası kapanış), `[atla]`'yı siler."""
    ayarlar = {
        yol: budama.Ayar(set(a.get("kok", [])), set(a.get("sil", [])),
                         {s: set(y) for s, y in a.get("yontem_sil", {}).items()})
        for yol, a in tarif["budama"].items()
    }  # fmt: skip
    budama.kapanis(kok, ayarlar, "src")
    for yol in tarif["atla"]["dosyalar"]:
        (kok / yol).unlink()


def bicimle(kok: Path) -> None:
    """Bağımlılıkları kurar (`uv sync`), kullanılmayan içe almayı ve sırayı düzeltir, biçimler."""
    uv = ["uv", "run", "--directory", str(kok), "--frozen", "--quiet"]
    subprocess.run(["uv", "sync", "--directory", str(kok), "--quiet"], check=True)
    subprocess.run([*uv, "ruff", "check", "--fix-only", "--select", "F401,I", "-q", "."], check=True)
    subprocess.run([*uv, "ruff", "format", "-q", "."], check=True)


def commit(kok: Path, tarif: dict, lonca: Path, ref: str) -> str:
    """Tek taşıma commit'i: yazar ve tarih sabit (kaynak ucun tarihi), ileti kaynak ucu anar."""
    sha, tarih = git("log", "-1", "--format=%H %cI", ref, cwd=lonca).split()
    ad, eposta = tarif["kaynak"]["yazar"], tarif["kaynak"]["eposta"]
    ortam = {"GIT_AUTHOR_DATE": tarih, "GIT_COMMITTER_DATE": tarih, "GIT_AUTHOR_NAME": ad,
             "GIT_COMMITTER_NAME": ad, "GIT_AUTHOR_EMAIL": eposta, "GIT_COMMITTER_EMAIL": eposta}  # fmt: skip
    git("add", "-A", cwd=kok)
    ileti = f"Taşıma: Keşifçi Lonca'dan ayrı repoya (kaynak {sha[:12]})\n\ntasima/tasi.py ile üretildi."
    git("commit", "-q", "-m", ileti, cwd=kok, ortam=ortam)
    return git("rev-parse", "HEAD", cwd=kok).strip()


def main() -> None:
    """Komut satırı girişi."""
    ayr = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ayr.add_argument("--lonca", type=Path, default=Path.home() / "dev/lonca")
    ayr.add_argument("--hedef", type=Path, required=True)
    ayr.add_argument("--tarif", type=Path, default=BURASI / "tasima.toml")
    ayr.add_argument("--dogrula", action="store_true", help="sonda test, lint, tip ve sınır")
    arg = ayr.parse_args()
    tarif = tomllib.loads(arg.tarif.read_text(encoding="utf-8"))
    lonca, hedef, ref = arg.lonca.resolve(), arg.hedef.resolve(), tarif["kaynak"]["ref"]
    temiz_baslat(lonca, hedef, ref)
    harita = yol_haritasi(hedef, tarif["yollar"])
    print(f"tasi: {len(harita)} yol (eski adlar dahil) korunuyor", file=sys.stderr)
    filtrele(hedef, harita)
    uretim.toml_uret(hedef, tarif["uret"], lambda yol: git("show", f"{ref}:{yol}", cwd=lonca))
    degistir(hedef, tarif["degistir"])
    yamala(hedef, tarif["yama"])
    buda(hedef, tarif)
    uretim.kit_kopyala(BURASI / "kit", hedef, lonca, ref)
    uretim.hepsini_sar(hedef)
    uretim.kendini_kopyala(BURASI, hedef / "tasima")
    bicimle(hedef)
    print(f"tasi: commit {commit(hedef, tarif, lonca, ref)}", file=sys.stderr)
    if arg.dogrula:
        uretim.dogrula(hedef)


if __name__ == "__main__":
    main()
