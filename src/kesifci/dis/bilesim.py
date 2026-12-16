"""Girişlerin ortak bileşimi (tek yer; `kos`, `dogrula`, `devir`): `ayar.toml`'dan akış ayarı,
kimlik ayrımı, sabit vekilin seçilebilirliği ve Claude koşucusu."""

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from omurga.baglayicilar import sema
from omurga.baglayicilar.claude_cli import ClaudeKosucu, izin_ayari
from omurga.baglayicilar.codex_cli import CodexGoz
from omurga.baglayicilar.dosya import toml_oku
from omurga.baglayicilar.surec import Ortam, en_kucuk_ortam
from omurga.baglayicilar.yalitim import Sarici, YalitimHatasi, mac_sarici, sarici
from omurga.cekirdek.turler import GuvenAyari, KapiAyari, KotaAyari
from omurga.kurallar.guven import DURUM_DEVIR
from omurga.portlar import AkisAyari

DENEME_ONEKI = "deneme/"
OKUYAN_ARACLAR = {"", "Read", "Grep", "Glob"}  # dış yalıtımsız koşabilen tek araçlar
KOTA = KotaAyari(esik_yuzde=80, gunluk_tavan=20)  # omurga §6, §2b G0+1 (tahmin); tek yer


def kimlik_ayrimi(ayar: dict) -> datetime | None:
    """`kimlik_ayrimi` (iş 3.4) saat dilimli TOML zamanıysa o; değilse None (onay sayılmaz)."""
    ayrim = ayar.get("kimlik_ayrimi")
    return ayrim if isinstance(ayrim, datetime) and ayrim.tzinfo is not None else None


def kaynak_adlari() -> frozenset[str]:
    """Kaynak kaydındaki (omurga/kaynaklar.toml) kaynak adları (`hazir_arac.bakilan_kaynaklar`)."""
    return frozenset(k["ad"] for k in toml_oku("omurga/kaynaklar.toml")["kaynak"])


def akis_ayari(ayar: dict, durumlar: tuple[str, ...] = DURUM_DEVIR) -> AkisAyari:
    """Akışın verisi `ayar.toml`'dan: güven (aşamanın kart durumlarıyla), kapı, ek göz, brif şeması,
    göz aileleri, kaynak adları."""
    guven = GuvenAyari(ayar["sahip"], ayar["mudur"], kimlik_ayrimi(ayar), durumlar, gosterim(ayar))
    desenler = toml_oku("pyproject.toml")["tool"]["pytest"]["ini_options"]["python_files"]
    kapi = KapiAyari(tuple(ayar["kapi"]["kilitli"]), tuple(desenler))
    aileler, ek_goz = tuple(ayar["model"]["goz_aileleri"]), tuple(ayar["kapi"]["ek_goz"])
    return AkisAyari(guven, kapi, ek_goz, sema.denetleyici("brif"), aileler, kaynak_adlari())


def gosterim(ayar: dict) -> bool:
    """Ayar gösterim tabanının mı (`deneme_tabani` bir `deneme/` dalı; main'de alan yok)."""
    taban = ayar.get("deneme_tabani")
    return isinstance(taban, str) and taban.startswith(DENEME_ONEKI)


def vekil_secilebilir(ayar: dict) -> bool:
    """Sabit vekil yalnız gösterim tabanında: `deneme_tabani` `deneme/` dalı, müdür sahipten ayrı
    kimlik ve kimlik ayrımı yazılı. main'in ayarı (müdür = sahip, ayrım yok) hiçbirini tutmaz."""
    ayri = bool(ayar.get("mudur")) and ayar.get("mudur") != ayar.get("sahip")
    return gosterim(ayar) and ayri and bool(kimlik_ayrimi(ayar))


def gozler(ayar: dict, dizin: Path, olcum: list[dict]) -> tuple[CodexGoz, CodexGoz]:
    """İki aile: Claude (kalfa, boş dizinde, ARAÇSIZ) ve Codex; şema ve çelişki denetimi aynı
    (devir ve tuzak seti aynı gözleri kurar)."""
    hukum_semasi, denetle = sema.oku("hukum"), sema.denetleyici("hukum")
    claude = claude_kosucu(ayar, dizin, olcum, araclar="")  # göz araçsız (H11)
    calistir = lambda i: claude.goz(i, hukum_semasi)  # noqa: E731  # bileşim
    sarmalayici = codex_sarmalayici(ayar)
    return (
        CodexGoz("claude", hukum_semasi, denetle, {}, olcum, calistir=calistir),
        CodexGoz("codex", hukum_semasi, denetle, en_kucuk_ortam(), olcum, sarmalayici=sarmalayici),
    )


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
    profil, ortam = toml_oku("omurga/profiller.toml"), en_kucuk_ortam()
    model = ayar["model"]["sinif"]["kalfa"]
    izin, sar = izin_ayari(profil["ortak"]), sarici_sec(profil, ortam.get("HOME", ""), web=web)
    kosucu = ClaudeKosucu(model, Ortam(dizin, ortam), izin, olcum, sar=sar, **ek)
    if sar is None and not set(kosucu.araclar.split(",")) <= OKUYAN_ARACLAR:
        raise YalitimHatasi(f"yalıtım kapalıyken yalnız okuyan araç: {kosucu.araclar!r}")
    return kosucu
