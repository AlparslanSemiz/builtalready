"""Lonca tarafının köprü yaması (uygulamaz, yalnız üretir): Lonca'nın `ref`'indeki dosyalardan
`once/` ve `sonra/` ağacı kurar, `kopru_kit/`'i ekler, `git diff --no-index` ile yama yazar.

    python3 tasima/kopru.py --lonca ~/dev/lonca --cikti lonca-yama/
"""

import argparse
import re
import shutil
import subprocess
from pathlib import Path

import uretim

BURASI = Path(__file__).resolve().parent
# dosya → [(desen, yeni, beklenen eşleşme sayısı)]
DEGISIKLIK = {
    "omurga/__main__.py": [
        (
            r'    "once-var-mi": \("omurga\.kesif\.once_var_mi", "main", True\),\n(    "[a-z-]+": \("omurga\.kesif\..*\n)+',
            '    "once-var-mi": ("omurga.giris.kesifci", "once_var_mi", True),  # Keşifçi: ayrı repo\n'
            '    "katalog-kur": ("omurga.giris.kesifci", "katalog_kur", True),\n'
            '    "taze-kur": ("omurga.giris.kesifci", "taze_kur", True),\n'
            '    "gomme-kur": ("omurga.giris.kesifci", "gomme_kur", True),\n'
            '    "ihtiyac-kur": ("omurga.giris.kesifci", "ihtiyac_kur", True),\n'
            '    "kaynak-kur": ("omurga.giris.kesifci", "kaynak_kur", True),\n',
            1,
        ),
    ],
    "pyproject.toml": [
        (r'gomme = \["fastembed[^\n]*\n', "", 1),
        (r' "omurga\.kesif\.kurallar",', "", 1),
        (r' "omurga\.kesif",', "", 1),
        (r'"omurga\.kesif \| omurga\.etiket",[^\n]*', '"omurga.etiket",', 1),
        (r"# Keşifçi paketi \(K-332\).*?(?=\[tool\.vulture\])", "", 1),
    ],
    "omurga/test_baglanti.py": [(r', "kesif"\)', ")", 1)],
    "omurga/test_saflik.py": [(r', "kesif/kurallar"\)', ")", 1)],
    "omurga/test_satir.py": [(r'"omurga/kesif/once_var_mi\.py"', '"omurga/giris/kesifci.py"', 1)],
    "omurga/kaynaklar.toml": [
        (r'^referans = "omurga/kesif/[^"]*"', 'referans = "omurga/giris/kesifci.py"', 20),
    ],
    "omurga/sinirlar.toml": [
        (r'"omurga/kesif/test_once_var_mi\.py::test_bicimsiz_cevap_taranamadi_olur"',
         '"omurga/test_ag.py::test_json_oku_beklenmeyen_tur_taranamadi"', 1),
    ],
}
# blok düzeyinde silinenler: (dosya, dizi, blokta aranan regex, beklenen sayı)
BLOK_SIL = [
    ("omurga/kaynaklar.toml", "yazilan", r'^yol = "omurga/kesif/', 51),
]
KOPRU_KAYDI = """
[[yazilan]]
ad = "kesifci_kopru"
yol = "omurga/giris/kesifci.py"
neden = "Keşifçi ayrı repoya taşındı (kesifci; kayıtları orada `kayit/yazilan.toml`). Köprü yalnız komut adlarını, `LONCA_*` ayarlarını ve Lonca'nın kaynak kaydını sabit sürümlü `uvx` çağrısına çevirir; hazırı: `uvx` (sürüm sabitleme, önbellek), yazılan yalnız eşleme."
aranan = ["run pinned python cli from git", "uvx pinned git tool wrapper"]
son_bakis = "2026-12-16"
bakis_sikligi = "ceyreklik"
"""


def bloklari_sil(metin: str, dizi: str, desen: str, beklenen: int) -> str:
    """`[[dizi]]` bloklarından `desen` taşıyanları siler; sayı beklenenden azsa durur (yeni modül ekler)."""
    bloklar = uretim._bloklar(metin)  # noqa: SLF001  # aynı taşıma aracının iç yardımcısı
    sil = [b for ad, b in bloklar if ad == dizi and re.search(desen, b, re.M)]
    if len(sil) < beklenen:
        raise SystemExit(f"kopru: {dizi} '{desen}' {len(sil)} blok (en az {beklenen} beklendi)")
    return "".join(b for ad, b in bloklar if b not in sil)


def git_show(lonca: Path, ref: str, yol: str) -> str:
    """Lonca'nın `ref`'indeki dosya."""
    return subprocess.run(["git", "show", f"{ref}:{yol}"], cwd=lonca, check=True,
                          capture_output=True, text=True).stdout  # fmt: skip


def main() -> None:
    """Komut satırı girişi."""
    ayr = argparse.ArgumentParser()
    ayr.add_argument("--lonca", type=Path, default=Path.home() / "dev/lonca")
    ayr.add_argument("--ref", default="refs/remotes/origin/main")
    ayr.add_argument("--cikti", type=Path, required=True)
    arg = ayr.parse_args()
    is_ = arg.cikti / "agac"
    shutil.rmtree(is_, ignore_errors=True)
    for yol, kurallar in DEGISIKLIK.items():
        metin = git_show(arg.lonca, arg.ref, yol)
        (is_ / "a" / yol).parent.mkdir(parents=True, exist_ok=True)
        (is_ / "a" / yol).write_text(metin, encoding="utf-8")
        for dosya, dizi, desen, sayi in BLOK_SIL:
            metin = bloklari_sil(metin, dizi, desen, sayi) if dosya == yol else metin
        if yol == "omurga/kaynaklar.toml":
            metin = metin.rstrip("\n") + "\n" + KOPRU_KAYDI
        for desen, yeni, beklenen in kurallar:
            bayrak = re.S if "?=" in desen else re.M
            metin, n = re.subn(desen, lambda _, y=yeni: y, metin, flags=bayrak)
            if n != beklenen:
                raise SystemExit(
                    f"kopru: {yol}: '{desen[:40]}' {n} kez eşleşti ({beklenen} beklendi)"
                )
        (is_ / "b" / yol).parent.mkdir(parents=True, exist_ok=True)
        (is_ / "b" / yol).write_text(metin, encoding="utf-8")
    shutil.copytree(BURASI / "kopru_kit", is_ / "b", dirs_exist_ok=True)
    fark = subprocess.run(
        ["git", "diff", "--no-index", "--src-prefix=", "--dst-prefix=", "a", "b"],
        cwd=is_, capture_output=True, text=True, check=False,
    ).stdout  # fmt: skip
    (arg.cikti / "kopru.patch").write_text(fark, encoding="utf-8")
    print(f"kopru: {arg.cikti / 'kopru.patch'} ({fark.count(chr(10))} satır)")


if __name__ == "__main__":
    main()
