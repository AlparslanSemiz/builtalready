"""Model sürecinin dış yalıtımı (iş 3.1): bubblewrap bütün `claude` sürecini sarar, çünkü Claude
Code'un Bash sandbox'ı Read, Edit ve Write araçlarını kapsamaz. Kök dosya sistemi boştur: yalnız
`okunur` yollar salt okur, çalışma dizini, boş ev ve boş `/tmp` yazılır; süreçler ayrı pid
alanındadır. Ağı süzmez: Bash'in alan adını içerideki yerleşik sandbox, sürecin çıkışını
nftables tutar. Deney: `arastirma/yalitim-ve-kosucu.md` "Deney 16.12". Mac'te (yalnız Keşifçi'nin
web koşusu) aynı sözleşmeyi Seatbelt (`sandbox-exec`) verir: `mac_profili`, `mac_sarici`; deney
aynı belgenin "Mac" bölümünde."""

import re
import shutil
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


# Mac: Seatbelt. Her şey yasak; aşağıdakiler ve `[yalitim_mac]` yalnız açar (son kural kazanır).
SBPL_TABAN = (
    "(version 1)", "(deny default)", "(allow process-fork)", "(allow sysctl-read)",
    "(allow signal (target same-sandbox))", '(allow file-write-data (literal "/dev/null"))',
)  # fmt: skip
KOK_BAGLARI = ("/etc", "/var")  # `/private`'a giden bağlar: yalnız `stat` (yol çözülsün)
ANAHTARLIK = Path("Library/Keychains/login.keychain-db")  # evden göreli; CLI'ın kendi girişi orada
DENEME = "(version 1)(allow default)"


@dataclass(frozen=True)
class MacProfil:
    """`profiller.toml` `[yalitim_mac]`: araç, salt okur yollar, çalışabilen yardımcılar, mach
    hizmetleri, yerel soketler ve tek uzak port."""

    arac: str
    okunur: tuple[str, ...]
    calisir: tuple[str, ...]
    mach: tuple[str, ...]
    soket: tuple[str, ...]
    port: int


def _sbpl(tur: str, yollar: tuple[str, ...]) -> str:
    """`(tur "yol") …`; tırnak, ters bölü ya da satır sonu taşıyan değer profile girmez."""
    if any(k in y for y in yollar for k in '"\\\n'):
        raise YalitimHatasi(f"profile girmeyen karakter: {yollar}")
    return " ".join(f'({tur} "{y}")' for y in yollar)


def _kilit(ev: Path) -> str:
    """Anahtarlık yazımının yan dosyaları: kilit (`.fl<onaltılık>`) ve atomik kaydın geçici
    kopyası (`login.keychain-db.sb-…`); yalnız bu ad kalıpları, yoldaki harf, rakam ve `/_-`
    dışı karakter düz eşlenir (`[.]`)."""
    yol = str(ev / ANAHTARLIK.parent)
    if any(k in yol for k in '"\\\n[]^'):
        raise YalitimHatasi(f"profile girmeyen karakter: {yol}")
    kalip = "".join(k if k.isalnum() or k in "/_-" else f"[{k}]" for k in yol)
    return f'(regex #"^{kalip}/([.]fl[0-9A-F]+|login[.]keychain-db[.]sb-[0-9A-Za-z-]+)$")'


def mac_profili(profil: MacProfil, ikili: Path, dizin: Path, ev: Path) -> str:
    """Seatbelt profili (saf). Okuma: sistem yolları, `ikili`, koşu dizini ve evdeki anahtarlık;
    yazma: koşu dizini ve anahtarlık (yenilenen giriş); çalıştırma: `ikili` ve yardımcılar; ağ:
    yalnız `port`, localhost hariç, ve ad çözücü soketi. Yolların ataları yalnız `stat`."""
    calisir, anahtar = (str(ikili), *profil.calisir), str(ev / ANAHTARLIK)
    okunur, yazilir = (*profil.okunur, *calisir), (str(dizin), anahtar)
    atalar = {str(u) for y in (*okunur, *yazilir) for u in Path(y).parents}
    ust = tuple(sorted(atalar | set(KOK_BAGLARI)))
    return "\n".join([
        *SBPL_TABAN,
        f"(allow process-exec {_sbpl('literal', calisir)})",
        f'(allow file-read* (literal "/") {_sbpl("subpath", okunur)})',
        f"(allow file-read-metadata {_sbpl('literal', ust)})",
        f"(allow file-read* file-write* {_sbpl('subpath', yazilir)} {_kilit(ev)})",
        f"(allow mach-lookup {_sbpl('global-name', profil.mach)})",
        f'(allow network-outbound (remote tcp "*:{profil.port}") {_sbpl("literal", profil.soket)})',
        '(deny network-outbound (remote ip "localhost:*"))',
    ])  # fmt: skip


def mac_sar(komut: list[str], dizin: Path, ev: Path, profil: MacProfil) -> list[str]:
    """Komut (ilki çözülmüş ikili) → sarılmış komut (saf). CLI'ın evi koşu dizinidir: durum
    dosyaları orada doğar ve koşuyla silinir; gerçek evden yalnız anahtarlık görünür."""
    if not dizin.is_absolute() or dizin.is_relative_to(ev) or ev.is_relative_to(dizin):
        raise YalitimHatasi(f"çalışma dizini mutlak, evin dışında olmalı: {dizin}")
    metin = mac_profili(profil, Path(komut[0]), dizin, ev)
    ev_ = [f"{ad}={dizin}" for ad in ("HOME", "TMPDIR", "CLAUDE_CODE_TMPDIR")]
    return ["/usr/bin/env", *ev_, profil.arac, "-p", metin, *komut]


def _mac_ev(dizin: Path, ev: Path) -> None:
    """Koşunun evi: yalnız gerçek anahtarlığa bağ (CLI girişini resmî yoldan, `security` bulur)."""
    bag = dizin / ANAHTARLIK
    bag.parent.mkdir(parents=True, exist_ok=True)
    if not bag.is_symlink():
        bag.symlink_to(ev / ANAHTARLIK)


def mac_sarici(ayar: dict, ev: str) -> Sarici | None:
    """`[yalitim_mac]` ayarından sarmalayıcı; yalnız `acik = false` ise None. Araç koşmuyorsa,
    ikili ya da anahtarlık yoksa `YalitimHatasi` (komut hiç koşmaz)."""
    if ayar["acik"] is False:
        return None
    if ayar["acik"] is not True or not isinstance(ayar["port"], int):
        raise YalitimHatasi("`[yalitim_mac]` ayarı okunamadı (`acik`, `port`)")
    okunur, calisir = tuple(ayar["okunur"]), tuple(ayar["calisir"])
    profil = MacProfil(ayar["arac"], okunur, calisir, tuple(ayar["mach"]), tuple(ayar["soket"]),
                       ayar["port"])  # fmt: skip
    try:
        calistir([profil.arac, "-p", DENEME, "/usr/bin/true"], zaman_asimi=SURUM_SURESI)
    except (OSError, Hata, ZamanAsimi) as hata:
        raise YalitimHatasi(f"yalıtım aracı koşmuyor: {profil.arac}") from hata

    def sar_(komut: list[str], dizin: Path) -> list[str]:
        ev_, ikili = _coz(Path(ev)), _coz(Path(shutil.which(komut[0]) or komut[0]))
        if not (ev_ / ANAHTARLIK).is_file():
            raise YalitimHatasi(f"anahtarlık yok: {ev_ / ANAHTARLIK}")
        dizin_ = _coz(dizin)
        sarili = mac_sar([str(ikili), *komut[1:]], dizin_, ev_, profil)
        _mac_ev(dizin_, ev_)
        return sarili

    return sar_
