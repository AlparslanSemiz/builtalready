"""Web adaylarının doğrulaması (ağ; `omurga/kesif/web.py` çağırır): `sahip/ad` GitHub'ın `repos/`
uç noktasıyla okunur (arama kotası harcamaz); 404 düşer (uydurma), arşivli, çatal ve taşınmış depo
işaretlenir. Paket adı ecosyste.ms kayıt uç noktasıyla doğrulanır; bulunmayan düşer, deposu
GitHub'daysa depo da okunur. Okunamayan (kota, ağ) aday düşer ve ayrı sayılır: uydurma sayılmaz."""

import functools
import urllib.parse
from typing import Any

from omurga.kesif import kaynaklari as kk
from omurga.kesif import zengin as zg
from omurga.kesif._dis import json_oku
from omurga.kesif.kurallar import temel
from omurga.kesif.kurallar.temel import temizle
from omurga.kesif.kurallar.web_suz import URL, WebAday

ECO_KAYIT = {"pypi": "pypi.org", "npm": "npmjs.org", "crates": "crates.io",
             "go": "proxy.golang.org"}  # fmt: skip
ECO = "https://packages.ecosyste.ms/api/v1/registries/{kayit}/packages/{ad}"
DOGRULAMA_AZAMI = 40  # aday: bir turda en çok bu kadarı okunur (GitHub REST oran sınırı)


def _kayit_linki(veri: dict[str, Any]) -> str:
    """Paketin bağlantısı yalnız doğrulanmış kayıttan (`registry_url`, kimliksiz https); modelin
    "görüldüğü yer" adresi hiçbir zaman adayın bağlantısı olmaz. Yoksa boş."""
    link = temizle(veri.get("registry_url") or "").strip()
    return link if URL.fullmatch(link) else ""


def _paketten_depo(a: WebAday) -> tuple[str | None, str, str]:
    """(GitHub `sahip/ad` ya da None, durum, kayıt bağlantısı): paket kayıtta yoksa
    `paket_yok`; kayıtta var ama deposu GitHub'da değilse `depo_disi`."""
    kayit = ECO_KAYIT.get(a["kayit"])
    if kayit is None:  # "other": ad `sahip/ad` biçimindeyse depo sayılır
        return (a["ad"], "depo", "") if temel.depo_mu(a["ad"]) else (None, "paket_yok", "")
    adres = ECO.format(kayit=kayit, ad=urllib.parse.quote(a["ad"], safe=""))
    try:
        veri = json_oku(kk.https_oku(adres))
    except kk.HATA as hata:
        return None, "paket_yok" if zg.bulunamadi(hata) else "okunamadi", ""
    if not isinstance(veri, dict):
        return None, "okunamadi", ""
    m = temel.GITHUB_LINKI.fullmatch(str(veri.get("repository_url") or ""))
    if m and temel.depo_mu(m.group(1)):
        return m.group(1), "depo", ""
    return None, "depo_disi", _kayit_linki(veri)


def _depo(ad: str) -> tuple[dict[str, Any] | None, str]:
    """(GitHub repo nesnesi ya da None, durum): 404 `uydurma`, öteki hata `okunamadi`."""
    try:
        veri = json_oku(kk.gh_oku(f"repos/{ad}"))
    except kk.HATA as hata:
        return None, "uydurma" if zg.bulunamadi(hata) else "okunamadi"
    return (veri, "depo") if isinstance(veri, dict) else (None, "okunamadi")


def _bir(a: WebAday) -> tuple[WebAday | None, str]:
    """Tek aday: (doğrulanmış aday ya da None, durum). Bağlantı yalnız doğrulamadan gelir: depo
    için `repos/` cevabının `html_url`'si (`temel.aday_repodan`), paket için kaydın sayfası;
    modelin adresleri yalnız `urller`'de."""
    ad, durum, link = (a["ad"], "depo", "") if a["kayit"] == "github" else _paketten_depo(a)
    if ad is None:
        if durum != "depo_disi":
            return None, durum
        bos = temel.bos_aday(a["ad"], link) | {"kaynak": ["web"]}
        return a | {"aday": bos, "bayrak": ["paket, deposu GitHub'da değil"]}, durum
    repo, durum = _depo(ad)
    if repo is None:
        return None, durum
    try:
        aday = temel.aday_repodan(repo)
    except ValueError:
        return None, "okunamadi"
    bayrak = [b for b, var in (("arşivli", repo.get("archived")), ("çatal", repo.get("fork")),
              (f"taşınmış: {ad}", aday["ad"].lower() != ad.lower())) if var]  # fmt: skip
    aday["kaynak"] = ["web"]
    return a | {"ad": aday["ad"], "aday": aday, "bayrak": bayrak}, "depo"


def dogrula(adaylar: list[WebAday]) -> tuple[list[WebAday], dict[str, int]]:
    """Adaylar eşzamanlı doğrulanır; (doğrulanan, sırası korunmuş; düşen sayaçları: `uydurma`
    GitHub 404, `paket_yok` kayıtta yok, `okunamadi` kota ya da ağ, `fazla` tavan dışı)."""
    secilen = adaylar[:DOGRULAMA_AZAMI]
    sayac = {"uydurma": 0, "paket_yok": 0, "okunamadi": 0, "fazla": len(adaylar) - len(secilen)}
    sonuc: dict[str, WebAday] = {}
    for gelecek in kk.eszamanli([functools.partial(_bir, a) for a in secilen]):
        try:
            a, durum = gelecek.result()
        except kk.HATA:
            a, durum = None, "okunamadi"
        if a is None:
            sayac[durum] = sayac.get(durum, 0) + 1
        elif a["ad"].lower() not in sonuc:  # taşınmış iki ad aynı depoya çıkabilir
            sonuc[a["ad"].lower()] = a
    return list(sonuc.values()), sayac
