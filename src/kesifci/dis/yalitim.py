"""Model sürecinin dış yalıtımı (iş 3.1): bubblewrap bütün `claude` sürecini sarar, çünkü Claude
Code'un Bash sandbox'ı Read, Edit ve Write araçlarını kapsamaz. Kök dosya sistemi boştur: yalnız
`okunur` yollar salt okur, çalışma dizini, boş ev ve boş `/tmp` yazılır; süreçler ayrı pid
alanındadır. Ağı süzmez: Bash'in alan adını içerideki yerleşik sandbox, sürecin çıkışını
nftables tutar. Deney: `arastirma/yalitim-ve-kosucu.md` "Deney 16.12"."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from omurga.baglayicilar.surec import Hata, ZamanAsimi, calistir

Sarici = Callable[[list[str], Path], list[str]]
SURUM = re.compile(r"bubblewrap (\d+)\.(\d+)\.(\d+)\s*")
SURUM_SURESI = 10
ALANLAR = (
    "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try",
    "--die-with-parent", "--new-session", "--cap-drop", "ALL",
    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",  # noqa: S108  # içerideki boş /tmp
)  # fmt: skip
# birleşik `/usr` (Debian): kök bağları içeride yeniden kurulur
BAGLAR = [a for d in ("bin", "lib", "lib64", "sbin") for a in ("--symlink", f"usr/{d}", f"/{d}")]


class YalitimHatasi(RuntimeError):
    """Yalıtım kurulamaz (araç yok, sürüm eski, dizin uygun değil): komut hiç koşmaz."""


@dataclass(frozen=True)
class Profil:
    """`profiller.toml` `[yalitim]`: aracın mutlak yolu, en az sürümü ve salt okur yollar."""

    arac: str
    en_az: tuple[int, int, int]
    okunur: tuple[str, ...]


def sar(komut: list[str], dizin: Path, ev: Path, profil: Profil) -> list[str]:
    """Komut → sarılmış komut (saf; yolları `sarici` çözer). `.git` boş ve salt okurdur: var
    olan gizlenir, yenisi yaratılamaz. `okunur`daki yol yoksa bubblewrap komutu başlatmaz."""
    if not (dizin.is_absolute() and ev.is_absolute()) or ev.is_relative_to(dizin):
        raise YalitimHatasi(f"çalışma dizini mutlak olmalı ve evi kapsamamalı: {dizin}")
    git = str(dizin / ".git")
    return [
        profil.arac, *ALANLAR,
        *(a for yol in profil.okunur for a in ("--ro-bind", yol, yol)), *BAGLAR,
        "--tmpfs", str(ev), "--bind", str(dizin), str(dizin),
        "--tmpfs", git, "--remount-ro", git, "--remount-ro", "/",
        "--chdir", str(dizin), "--", *komut,
    ]  # fmt: skip


def _coz(yol: Path) -> Path:
    """Sembolik bağı ve `..`'yı açılmış mutlak yol; göreli ya da olmayan yol `YalitimHatasi`."""
    if not yol.is_absolute():
        raise YalitimHatasi(f"yol mutlak olmalı: {yol}")
    try:
        return yol.resolve(strict=True)
    except (OSError, RuntimeError) as hata:
        raise YalitimHatasi(f"yol çözülemedi: {yol}") from hata


def surum_denetle(profil: Profil) -> None:
    """Araç yoksa, koşmuyorsa, sürümü okunamıyor ya da `en_az`dan eskiyse `YalitimHatasi`."""
    try:
        cikti = calistir([profil.arac, "--version"], zaman_asimi=SURUM_SURESI)
    except (OSError, Hata, ZamanAsimi) as hata:
        raise YalitimHatasi(f"yalıtım aracı koşmuyor: {profil.arac}") from hata
    surum = SURUM.fullmatch(cikti)
    if surum is None or tuple(map(int, surum.groups())) < profil.en_az:
        raise YalitimHatasi(f"yalıtım aracı {cikti.strip()!r}; en az {profil.en_az} gerekir")


def sarici(ayar: dict, ev: str) -> Sarici | None:
    """`[yalitim]` ayarından sarmalayıcı; yalnız `acik = false` ise None (koşu bugünkü gibi)."""
    if ayar["acik"] is False:
        return None
    surum = SURUM.fullmatch(f"bubblewrap {ayar['en_az_surum']}")
    if ayar["acik"] is not True or surum is None:
        raise YalitimHatasi("`[yalitim]` ayarı okunamadı (`acik`, `en_az_surum`)")
    en_az = (int(surum[1]), int(surum[2]), int(surum[3]))
    profil = Profil(ayar["arac"], en_az, tuple(ayar["okunur"]))
    surum_denetle(profil)
    return lambda komut, dizin: sar(komut, _coz(dizin), _coz(Path(ev)), profil)
