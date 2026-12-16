"""Girişlerin ortak bileşimi (tek yer; `kos`, `dogrula`, `devir`): `ayar.toml`'dan akış ayarı,
kimlik ayrımı, sabit vekilin seçilebilirliği ve Claude koşucusu."""

import sys
from pathlib import Path
from typing import Any

from kesifci.dis.claude_cli import ClaudeKosucu, izin_ayari
from kesifci.dis.dosya import toml_oku
from kesifci.dis.surec import Ortam, en_kucuk_ortam
from kesifci.dis.yalitim import Sarici, YalitimHatasi, mac_sarici, sarici

OKUYAN_ARACLAR = {"", "Read", "Grep", "Glob"}  # dış yalıtımsız koşabilen tek araçlar


def codex_sarmalayici(ayar: dict) -> str:
    """Codex çağrısının sertleştirilmiş sarmalayıcısı (`model.codex_sarmalayici`): `ocak`ta var
    (ayrı kimlik, maske, kapalı araçlar); yoksa boş (Mac'te doğrudan, aynı araç kısıtlarıyla)."""
    yol = ayar["model"].get("codex_sarmalayici", "")
    return yol if yol and Path(yol).exists() else ""


def sarici_sec(profil: dict, ev: str, *, web: bool) -> Sarici | None:
    """Dış yalıtımın tek seçimi: Mac'te yalnız Keşifçi'nin web koşusu Seatbelt'le
    (`[yalitim_mac]`); öteki her koşu ve Linux `[yalitim]` (bubblewrap)."""
    if web and sys.platform == "darwin":
        return mac_sarici(profil["yalitim_mac"], ev)
    return sarici(profil["yalitim"], ev)


def claude_kosucu(
    ayar: dict, dizin: Path, olcum: list[dict], *, web: bool = False, **ek: Any
) -> ClaudeKosucu:
    """Kalfa modeliyle (sonnet; Fable yok, I-337) boş dizinde, en küçük ortamda Claude koşucusu;
    yalıtım açıksa bütün süreç sarılı (`sarici_sec`; kurulamazsa hata, model çağrılmaz).
    Okuma dışında araç (Bash, Edit, Write…) yalıtımsız verilemez."""
    profil, ortam = toml_oku("profiller.toml"), en_kucuk_ortam()
    model = ayar["model"]["sinif"]["kalfa"]
    izin, sar = izin_ayari(profil["ortak"]), sarici_sec(profil, ortam.get("HOME", ""), web=web)
    kosucu = ClaudeKosucu(model, Ortam(dizin, ortam), izin, olcum, sar=sar, **ek)
    if sar is None and not set(kosucu.araclar.split(",")) <= OKUYAN_ARACLAR:
        raise YalitimHatasi(f"yalıtım kapalıyken yalnız okuyan araç: {kosucu.araclar!r}")
    return kosucu
