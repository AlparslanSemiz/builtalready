"""Dosya bağdaştırıcısı: repo kökünden göreli TOML okuma ve koşu kaydı deposu (alanlar/omurga-mvp.md
§2 madde 11; `KayitDeposu` + `KotaOlcer`). Kayıtlar işçinin yalıtımına bağlanmayan dizindedir
(`ocak`'ta `/var/lib/lonca/kosu/`, Mac'te `~/.local/state/lonca/kosu/`); her kayıt yazılmadan önce
bütün dizgeleriyle maskeden geçer."""

import json
import math
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from omurga.baglayicilar.surec import KOK
from omurga.cekirdek.turler import HATA_TAVANI, KosuKaydi, KotaOkumasi


def toml_oku(yol: str | Path) -> dict:
    """Repo kökünden göreli TOML dosyasını okur."""
    with (KOK / yol).open("rb") as f:
        return tomllib.load(f)


def toml_coz(bayt: bytes) -> dict:
    """Bir kez okunmuş dosya baytlarından TOML (karma ve içerik aynı bayttan); UTF-8 ve TOML hatası
    `ValueError`."""
    return tomllib.loads(bayt.decode("utf-8"))


def maskeli(deger: object, maske: Callable[[str], str]) -> object:
    """Kayda giden her dizge (iç içe) maskeden geçer ve kısaltılır; tek nokta."""
    if isinstance(deger, str):
        return maske(deger)[:HATA_TAVANI]
    if isinstance(deger, list):
        return [maskeli(d, maske) for d in deger]
    if isinstance(deger, dict):
        return {k: maskeli(d, maske) for k, d in deger.items()}
    return deger


@dataclass(frozen=True)
class DosyaKayitDeposu:
    """Koşu başına `<run_id>.json` (zaman önekli, sıralı); aynı kaydın yeniden yazımı üstüne."""

    dizin: Path
    maske: Callable[[str], str]

    def yaz(self, kayit: KosuKaydi) -> None:
        """Kaydı maskeleyip atomik yazar; ilk yazımda `run_id` verir."""
        if not kayit.run_id:
            kayit.run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S%f}-{kayit.kart}-{uuid4().hex[:8]}"
        self.dizin.mkdir(parents=True, exist_ok=True, mode=0o700)
        metin = json.dumps(maskeli(asdict(kayit), self.maske), ensure_ascii=False, indent=1)
        gecici = self.dizin / f".{kayit.run_id}.tmp"
        gecici.write_text(metin, encoding="utf-8")
        gecici.replace(self.dizin / f"{kayit.run_id}.json")

    def _kayitlar(self) -> list[dict | None]:
        """Kayıtlar eskiden yeniye; okunamayan dosya None (yerinde durur: okuyan karar verir)."""
        kayitlar: list[dict | None] = []
        for yol in sorted(self.dizin.glob("*.json")):
            try:
                veri = json.loads(yol.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                veri = None
            kayitlar.append(veri if isinstance(veri, dict) else None)
        return kayitlar

    def _son_claude_olcumu(self) -> dict | None:
        """En yeni Claude ölçümü (Codex ölçümünde kota yoktur); ondan sonra okunamayan kayıt varsa
        None: o kayıt daha yeni bir Claude koşusu olabilir (eski okumaya dönülmez)."""
        for kayit in reversed(self._kayitlar()):
            if kayit is None:
                return None
            olcumler = [o for a in kayit.get("adimlar") or [] for o in a.get("kullanim") or []]
            if claude := [o for o in olcumler if o.get("model") != "codex"]:
                return claude[-1]
        return None

    def kota_oku(self) -> KotaOkumasi | None:
        """Yalnız son Claude koşusunun okuması; yoksa, okunamazsa ya da yüzde 0-100 arası sonlu bir
        sayı değilse None (tavanın yarısı)."""
        kota = (self._son_claude_olcumu() or {}).get("kota")
        if not isinstance(kota, dict):
            return None
        try:
            yuzde = float(kota["yuzde"])
            sifir = datetime.fromisoformat(kota["sifirlanma"])
        except (KeyError, TypeError, ValueError):
            return None
        return KotaOkumasi(yuzde, sifir) if math.isfinite(yuzde) and 0 <= yuzde <= 100 else None

    def bugun_kosu(self, gun: str) -> int:
        """`gun` (YYYY-AA-GG) günü başlayan model koşusu adımı sayısı (kota tavanı için)."""
        return sum(
            1
            for k in self._kayitlar()
            for a in (k or {}).get("adimlar") or []
            if str(a.get("basladi", "")).startswith(gun) and a.get("kullanim")
        )
