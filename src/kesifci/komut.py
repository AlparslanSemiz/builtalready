"""`once-var-mi` komut satırı (`once_var_mi` çağırır): ayrıştırıcı ve doğrulaması, komut koşusunun
açılışı (`hiz_ac`: kalıcı önbellek, GraphQL toplu okuma, GitHub hak koruması)."""

import argparse
import sys
from typing import Any, NoReturn

from omurga.kesif import hak, sinav, toplu
from omurga.kesif import kaynaklari as kk
from omurga.kesif import model as km
from omurga.kesif import paketler as kp
from omurga.kesif._dis import kaynaklar
from omurga.kesif.kurallar import siralama
from omurga.kesif.kurallar.temel import temizle

SORGU_AZAMI = 1000  # harf: daha uzun sorgu argparse hatası (kayıt eşleşmesi karesel büyürdü)
EPILOG = """örnek: omurga once-var-mi "markdown link checker" --json
tek sözcük ad aramasıdır; iki ve daha çok terimde model de sorulur (Codex, düşerse Claude)
Türkçe için model gerekir (sözlük İngilizce)
çıkış kodları: 0 tam, 1 hiçbir kaynak taranamadı (--olc: KALDI), 2 komut satırı hatası ya da
ölçülemedi, 3 sonuç eksik, 130 kesildi (Ctrl-C), 143 süre kutusu
(SIGTERM; ikisinde de stdout'a "KESİLDİ, sonuç yok")"""


class Ayristirici(argparse.ArgumentParser):
    """argparse'ın kendi hata iletisi de (bilinmeyen seçenek, fazladan argüman) terminale
    temizlenmiş gider (`temizle`: ham ESC ve biçim karakteri yok)."""

    def error(self, message: str) -> NoReturn:
        """Kullanım satırı ve temizlenmiş hata iletisi, çıkış 2."""
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {temizle(message)}\n")


def ayristirici() -> argparse.ArgumentParser:
    """`once-var-mi` ayrıştırıcısı (sınav ve amaç bayrakları dahil)."""
    ayr = Ayristirici(
        prog="omurga once-var-mi", description="Yazmadan önce hazır araç ara.", epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    ayr.add_argument("sorgu", nargs="?")
    ayr.add_argument(
        "--kol", help="kolun awesome listelerini de ekle (kaynaklar.toml'daki kol adı)"
    )
    ayr.add_argument(
        "--yazilan", help="kendi yazdığımız parça: saklı sorgularıyla daha iyisi çıktı mı yokla"
    )
    ayr.add_argument("--json", action="store_true", help="brifin hazir_arac alanına uygun JSON")
    ayr.add_argument("--hepsi", action="store_true", help="tabloda bütün adaylar (varsayılan 15)")
    ayr.add_argument("--olc", action="store_true", help="altın sorgu setinde isabeti ölç (ağ)")
    ayr.add_argument(
        "--yildizli", action="store_true", help="sahibin GitHub yıldızlarını da tara (gh girişi)"
    )
    ayr.add_argument("--modelsiz", action="store_true", help="model yolunu (Codex, Claude) kapat")
    ayr.add_argument("--derin", action="store_true", help="web aramasıyla aday (LONCA_WEB; ikisi)")
    sinav.bayraklar(ayr)
    km.amac.bayraklar(ayr)
    return ayr


def dogrula(ayr: argparse.ArgumentParser, arg: argparse.Namespace) -> None:
    """Komut satırı: tam bir sorgu ya da --yazilan; sorgu `SORGU_AZAMI` harfi aşmaz ve arama terimi
    taşır; --kol kaynaklar.toml'daki bir kol."""
    sorgu = (arg.sorgu or "").strip()
    if bool(arg.yazilan) == bool(sorgu):
        ayr.error("sorgu ya da --yazilan ver (yalnız biri)")
    if sorgu.startswith("--"):  # boşluklu tek argümanı argparse sorgu sanar
        ayr.error(f"sorgu '--' ile başlayamaz (seçenek mi?): {temizle(sorgu)[:60]}")
    if len(sorgu) > SORGU_AZAMI:
        ayr.error(f"sorgu en çok {SORGU_AZAMI} harf olur ({len(sorgu)})")
    terimler, dil = siralama.terimler(sorgu, kk.sozluk())
    if sorgu and not terimler and dil is None:
        ayr.error("sorgu arama terimi taşımıyor (yalnız noktalama ya da dolgu sözcüğü)")
    kollar = {a for k in kaynaklar.yukle()["kaynak"] for a in alanlar(k)} - {"genel"}
    if arg.kol is not None and arg.kol not in kollar:
        ayr.error(f"bilinmeyen kol: {temizle(arg.kol)} (bilinenler: {', '.join(sorted(kollar))})")


def alanlar(k: dict[str, Any]) -> list[str]:
    """Kaynağın alanları (tek ad ya da liste)."""
    return k["alan"] if isinstance(k["alan"], list) else [k["alan"]]


def hiz_ac() -> None:
    """Komut koşusunda: depo ölçüsü ve README'nin kalıcı önbelleği ve GraphQL toplu okuması
    (`toplu`), çekirdek hak okuması; hak azsa kısık kip ve tek satır (`hak`)."""
    toplu.ac(kp.onbellek_dizini() / "github-depo")
    hak.oku()
    if hak.kisik():
        print(hak.kisik_satiri(), file=sys.stderr)
