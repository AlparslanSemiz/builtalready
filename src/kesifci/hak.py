"""GitHub çekirdek (REST) hakkının koruması: komut koşu başında kalan hakkı bir kez okur (`oku`;
`rate_limit` hak yemez). Kalan `HAK_TAVANI`'nın altındaysa araç kendini kısar (`kisik`: README
okunmaz, model alt sorguları zenginleşmez) ve bunu tek satırla yazar: `gh`'ı kullanan öteki işlere
pay kalır. Hak koşu içinde biterse (`bitti_mi`: GitHub'ın birincil kota iletisi) aday aday
"taranamadı" notları tek nedene iner (`isle`): "GitHub hakkı bitti, HH:MM'de açılır"; sonuç
eksik."""

import time

from omurga.kesif._dis import BICIM_HATASI, Taranamadi, github, json_oku

HAK_TAVANI = 500  # kalan çekirdek hak bunun altındaysa kısık kip
DURUM: dict[str, float | None] = {"kalan": None, "sifir": None}  # bilinmiyorsa None


def oku() -> None:
    """Çekirdek hakkı (kalan, sıfırlanma anı epoch) okur; okunamazsa bilinmiyor (kısılmaz)."""
    try:
        cekirdek = json_oku(github("rate_limit"))["resources"]["core"]
        DURUM.update(kalan=float(cekirdek["remaining"]), sifir=float(cekirdek["reset"]))
    except (Taranamadi, *BICIM_HATASI):
        DURUM.update(kalan=None, sifir=None)


def kisik() -> bool:
    """Kalan çekirdek hak `HAK_TAVANI`'nın altında mı (bilinmiyorsa hayır)."""
    kalan = DURUM["kalan"]
    return kalan is not None and kalan < HAK_TAVANI


def kisik_satiri() -> str:
    """Kısık kipin stderr satırı."""
    return (
        f"once-var-mi: GitHub hakkı az (kalan {DURUM['kalan']:.0f} < {HAK_TAVANI}): kısık kip, "
        "README okunmuyor, alt sorgular zenginleşmiyor"
    )


def bitti_mi(not_: str) -> bool:
    """Not GitHub'ın birincil kota iletisi mi ("API rate limit exceeded"; ikincil sınırın iletisi
    "exceeded a secondary rate limit" sayılmaz: o kısa bekler, `omurga.ag` yeniden dener)."""
    return "rate limit exceeded" in not_.lower()


def acilis() -> str:
    """Hakkın açılacağı yerel saat (HH:MM); bilinmiyorsa yeniden okunur, yine yoksa "?"."""
    if DURUM["sifir"] is None:
        oku()
    sifir = DURUM["sifir"]
    return "?" if sifir is None else time.strftime("%H:%M", time.localtime(sifir))


def isle(sonuc: dict) -> None:
    """Çekirdek hak bitmesinden düşen notlar (depo, README, liste) silinir, yerine tek eksik nedeni
    (`sonuc["eksik_ek"]`). Arama hakkı ayrıdır (30/dk): `kaynaklari.github_ara` bekler, atlanırsa
    "github-arama taranamadı" kalır."""
    bitenler = [
        ad for ad, not_ in sonuc["taranamadi"].items()
        if not ad.startswith("github-arama") and bitti_mi(str(not_))
    ]  # fmt: skip
    if not bitenler:
        return
    for ad in bitenler:
        del sonuc["taranamadi"][ad]
    sonuc.setdefault("eksik_ek", []).append(f"GitHub hakkı bitti, {acilis()}'de açılır")
