"""Dosya bağdaştırıcısı: repo kökünden göreli TOML okuma ve koşu kaydı deposu (alanlar/omurga-mvp.md
§2 madde 11; `KayitDeposu` + `KotaOlcer`). Kayıtlar işçinin yalıtımına bağlanmayan dizindedir
(`ocak`'ta `/var/lib/lonca/kosu/`, Mac'te `~/.local/state/lonca/kosu/`); her kayıt yazılmadan önce
bütün dizgeleriyle maskeden geçer."""

import json
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from omurga.akislar.kayit import maskeli
from omurga.baglayicilar.surec import KOK
from omurga.cekirdek.turler import KosuKaydi, KotaOkumasi


def toml_oku(yol):
    """Repo kökünden göreli TOML dosyasını okur."""
    with (KOK / yol).open("rb") as f:
        return tomllib.load(f)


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

    def _kayitlar(self) -> list[dict]:
        """Kayıtlar eskiden yeniye; okunamayan dosya atlanır (aranan bilgi yoksa sayılır)."""
        kayitlar = []
        for yol in sorted(self.dizin.glob("*.json")):
            try:
                veri = json.loads(yol.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if isinstance(veri, dict):
                kayitlar.append(veri)
        return kayitlar

    def brif_ozeti(self, no: int) -> str | None:
        """Müdürün en son kayda yazdığı alt kart özeti."""
        for kayit in reversed(self._kayitlar()):
            ozet = (kayit.get("brif_ozetleri") or {}).get(str(no))
            if isinstance(ozet, str):
                return ozet
        return None

    def _claude_olcumleri(self) -> list[dict]:
        """Claude koşularının ölçümleri eskiden yeniye (Codex ölçümünde kota yoktur)."""
        return [
            o
            for k in self._kayitlar()
            for a in k.get("adimlar") or []
            for o in a.get("kullanim") or []
            if o.get("model") != "codex"
        ]

    def kota_oku(self) -> KotaOkumasi | None:
        """Yalnız SON Claude koşusunun okuması; onda kota yoksa ya da okunamazsa None (eski okumaya
        dönülmez: tavanın yarısı)."""
        olcumler = self._claude_olcumleri()
        kota = olcumler[-1].get("kota") if olcumler else None
        if not isinstance(kota, dict):
            return None
        try:
            return KotaOkumasi(float(kota["yuzde"]), datetime.fromisoformat(kota["sifirlanma"]))
        except (KeyError, TypeError, ValueError):
            return None

    def bugun_kosu(self, gun: str) -> int:
        """`gun` (YYYY-AA-GG) günü başlayan model koşusu adımı sayısı (kota tavanı için)."""
        return sum(
            1
            for k in self._kayitlar()
            for a in k.get("adimlar") or []
            if str(a.get("basladi", "")).startswith(gun) and a.get("kullanim")
        )
