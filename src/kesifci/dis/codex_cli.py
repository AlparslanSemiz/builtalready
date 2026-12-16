"""Codex CLI bağdaştırıcısı: bağımsız göz (karşı aile; alanlar/omurga-mvp.md §2 madde 5, omurga §2
güven sınırı). Göz çalışma kopyasını görmez: brif, kapı çıktısı, fark ve teslim istemde metindir;
koşu boş geçici dizinde `-s read-only --ephemeral`, istem stdin'den (yazılıp kapanır), en küçük
ortamla. Çıktı şemaya
bizde yeniden bakılır; koşmayan, şemaya uymayan ya da kendi alanlarıyla çelişen hüküm `hukum_yok`
olur (kanıt eksik: dönüş saymaz)."""

import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kesifci.dis import goz_sozlesme
from kesifci.dis.surec import Ortam, ZamanAsimi, kos
from kesifci.dis.turler import HATA_TAVANI


def kullanim(jsonl: str) -> dict:
    """`--json` akışının `turn.completed` olaylarından sayaçlar; okunamayan satır atlanır."""
    girdi = cikti = onbellek = 0
    for satir in jsonl.splitlines():
        try:
            olay = json.loads(satir)
        except ValueError:
            continue
        u = (
            olay.get("usage")
            if isinstance(olay, dict) and olay.get("type") == "turn.completed"
            else None
        )
        if isinstance(u, dict):
            girdi += _sayi(u.get("input_tokens"))
            onbellek += _sayi(u.get("cached_input_tokens"))
            cikti += _sayi(u.get("output_tokens"))
    return {"girdi_token": girdi - onbellek, "onbellek_token": onbellek, "cikti_token": cikti}


def akis_hatasi(jsonl: str) -> str:
    """`--json` akışının son hata iletisi (`error` ya da `turn.failed`; ör. kullanım sınırı ve
    bitiş saati yalnız burada görünür); yoksa boş."""
    son = ""
    for satir in jsonl.splitlines():
        try:
            olay = json.loads(satir)
        except ValueError:
            continue
        if not isinstance(olay, dict):
            continue
        hata = olay.get("error") if olay.get("type") == "turn.failed" else olay
        if olay.get("type") in ("error", "turn.failed") and isinstance(hata, dict):
            son = str(hata.get("message") or son)
    return son


def _sayi(deger: object) -> int:
    """Token sayacı tamsayı değilse 0 (okunamayan sayaç ölçümü bozmaz)."""
    return deger if isinstance(deger, int) and not isinstance(deger, bool) else 0


@dataclass(frozen=True)
class CodexGoz:
    """`Goz` portu: `aile` yapılandırmadan (ayar `goz_aileleri`), modelin beyanından değil.
    `calistir` verilirse istem Codex yerine ona gider (Claude gözü: `ClaudeKosucu.goz`); şema,
    çelişki ve `hukum_yok` denetimi iki ailede aynıdır."""

    aile: str
    sema: dict
    denetle: Callable[[dict], list[str]]
    degiskenler: dict[str, str]
    olcum: list[dict]
    zaman_asimi: float = 600
    calistir: Callable[[str], tuple[dict | None, dict]] | None = None
    sarmalayici: str = ""  # `ocak`: root sahipli sarmalayıcı (ayar `model.codex_sarmalayici`)
    ust_bayraklar: tuple[str, ...] = ()  # `exec`'ten önceki bayraklar (Keşifçi web: `--search`)

    def sor(self, istem: str) -> dict | None:
        """Göz dışı tek soru (Keşifçi'nin model yolu): aynı koşu ve ayrıştırma, cevap şemaya
        bakılır; koşmayan ya da şemaya uymayan cevap None, nedeni `olcum`'un son kaydında."""
        try:
            veri, olcum = self._kos(istem)
        except OSError as yok:  # codex başlatılamadı (kurulu değil), geçici dizin yazılamadı
            veri, olcum = None, {"hata": f"codex koşmadı: {yok}"[:HATA_TAVANI]}
        except ValueError:  # çıktı geçersiz UTF-8 (metin kipinde çözülemedi)
            veri, olcum = None, {"hata": "çıktı okunamadı: geçersiz UTF-8"}
        if veri is not None and (sorunlar := self.denetle(veri)):
            olcum["hata"], veri = f"şemaya uymuyor: {sorunlar[:3]}", None
        self.olcum.append(olcum)
        return veri

    def _kos(self, istem: str) -> tuple[dict | None, dict]:
        """(hüküm verisi ya da None, ölçüm). Doğrudan ya da sarmalayıcıyla; ayrıştırma yalnız
        burada (güven sınırı, omurga/sinirlar.toml)."""
        try:
            kod, jsonl, metin, hata = (
                self._sarmalayicidan if self.sarmalayici else self._dogrudan
            )(istem)
        except ZamanAsimi:
            return None, {"hata": f"süre kutusu doldu ({self.zaman_asimi:g} sn)"}
        if self.sarmalayici and kod == 0:
            try:
                donus = json.loads(metin or "")
                goz_sozlesme.cikti_dogrula(donus)
            except (ValueError, TypeError) as bozuk:
                return None, {
                    "hata": f"sarmalayıcı çıktısı sözleşmeye uymuyor: {bozuk}"[:HATA_TAVANI]
                }
            kod, jsonl, metin, hata = (donus[a] for a in goz_sozlesme.CIKTI)
        olcum = kullanim(jsonl)
        if kod != 0 or metin is None:
            neden = akis_hatasi(jsonl)[:HATA_TAVANI] or hata[-HATA_TAVANI:]
            return None, olcum | {"hata": f"codex {kod}: {neden}"}
        try:
            veri = json.loads(metin)
        except ValueError as bozuk:
            return None, olcum | {"hata": f"çıktı okunamadı: {bozuk}"[:HATA_TAVANI]}
        if veri is None:
            return None, olcum | {"hata": "çıktı boş: null"}
        return veri, olcum

    def _dogrudan(self, istem: str) -> tuple[int, str, str | None, str]:
        """Mac ve yerel: `codex exec` boş dizinde; şema ve çıktı ayrı geçici dizinde."""
        with (
            tempfile.TemporaryDirectory(prefix="lonca-goz-") as bos,
            tempfile.TemporaryDirectory(prefix="lonca-goz-cikti-") as dis,
        ):
            sema, cikis = Path(dis) / "sema.json", Path(dis) / "hukum.json"
            sema.write_text(json.dumps(self.sema), encoding="utf-8")
            # istem stdin'den (`-`): tek argv dizgesinin tavanı (Linux 128 KB, E2BIG) yok; stdin
            # yazılıp kapanır, `codex exec` beklemez (< /dev/null'un karşılığı)
            komut = goz_sozlesme.codex_argv("codex", bos, str(sema), str(cikis))
            komut[1:1] = self.ust_bayraklar
            kod, jsonl, hata = kos(
                komut, Ortam(Path(bos), self.degiskenler, istem, self.zaman_asimi)
            )
            try:
                metin = cikis.read_text(encoding="utf-8") if cikis.exists() else None
            except (OSError, ValueError) as bozuk:  # disk, izin, geçersiz UTF-8
                return kod, jsonl, None, f"çıktı okunamadı: {bozuk}"
        return kod, jsonl, metin, hata

    def _sarmalayicidan(self, istem: str) -> tuple[int, str, str | None, str]:
        """`ocak`: `mufettis-codex` kimliğinde root sahipli sarmalayıcı, argümansız sudo; girdi ve
        çıktı `ortak/goz_sozlesme.py`. Ham akış çağırana gelmez; dönen metin `_kos`'ta ayrışır."""
        with tempfile.TemporaryDirectory(prefix="lonca-goz-") as bos:
            girdi = goz_sozlesme.girdi_yaz(istem, self.sema)
            kod, cikti, hata = kos(
                ["sudo", "-n", "-u", "mufettis-codex", self.sarmalayici],
                Ortam(Path(bos), self.degiskenler, girdi, self.zaman_asimi),
            )
        return kod, "", cikti, hata
