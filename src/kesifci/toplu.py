"""GitHub depo okumalarının toplu ve kalıcı yolu (hız ve çekirdek hakkı): depo ölçüsü
(`repos/sahip/ad`) ve README (`repos/sahip/ad/readme`) kullanıcı önbelleğinde saklanır (ölçü
`OLCU_TAZELIK`, README `README_TAZELIK`, GitHub'ın 404 "yok" cevabı `YOK_TAZELIK`). Ölçüler önce
GraphQL'le toplu okunur (`onoku`: `TOPLU` depo bir istek, ayrı puan hakkı; REST çekirdek hakkından
düşmez); cevap REST repo nesnesi biçimine çevrilir (`rest_bicimi`), çağıranlar aynı ayrıştırmayı
görür. GraphQL'in vermediği depo (bulunamayan, hata, `gh` yok) bugünkü yoldan, tek tek REST'le
okunur: 404, taşınma (GraphQL eski adı yeni depoya çözer) ve "taranamadı" anlamı aynı kalır.
Yalnız komut açar (`ac`); sınavın disk önbelleği (`--onbellek`) ve sınamalar eski yolu görür."""

import hashlib
import json
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from kesifci import onbellek
from kesifci._dis import BICIM_HATASI, Taranamadi, ag, gh_baglayici, json_oku
from kesifci.kurallar import temel

GUN = 24 * 3600
OLCU_TAZELIK, README_TAZELIK, YOK_TAZELIK = 7 * GUN, 30 * GUN, GUN  # saniye
TOPLU = 50  # depo: bir GraphQL isteği (≈ 1 puan)
DISK_AZAMI = 50 * 1024 * 1024  # bayt: açılışta budanır (en eskiden)
DEPO = re.compile(r"repos/([\w.-]+/[\w.-]+)(/readme)?")
ALANLAR = (
    "nameWithOwner url description homepageUrl stargazerCount createdAt pushedAt isArchived "
    "owner { __typename } "
    "licenseInfo { spdxId } primaryLanguage { name } repositoryTopics(first: 20) { nodes { topic "
    "{ name } } } issues(states: OPEN) { totalCount } pullRequests(states: OPEN) { totalCount }"
)
KALICI: dict[str, Path | None] = {"dizin": None}
SAYAC = {"graphql": 0, "disk": 0}


def ac(dizin: Path) -> None:
    """Kalıcı önbellek ve toplu okuma açık (komut çağırır); süresi dolan kayıt budanır."""
    onbellek.dizin_kur(dizin)
    onbellek.bakim(dizin, README_TAZELIK, DISK_AZAMI)
    KALICI["dizin"] = dizin


def anahtar(yol: str, parametre: dict[str, str | int] | None, ham: bool) -> str:
    """Koşu belleği anahtarı (`kaynaklari.gh_oku` ve toplu okuma aynı anahtarı kullanır)."""
    return repr(("github", yol, sorted((parametre or {}).items()), ham))


def _dosya(yol: str, ham: bool) -> Path | None:
    dizin = KALICI["dizin"]
    if dizin is None or onbellek.DURUM["dizin"] is not None or not DEPO.fullmatch(yol):
        return None
    return dizin / hashlib.sha256(f"{yol}|{ham}".encode()).hexdigest()


def kalici(yol: str, ham: bool, getir: Callable[[], str]) -> str:
    """Depo ölçüsü ya da README: tazeyse diskten, yoksa `getir` (ağ) ve diske; 404 "yok" olarak
    `YOK_TAZELIK` saklanır ve yine 404 `Taranamadi`'dir. Öteki hata saklanmaz."""
    if (dosya := _dosya(yol, ham)) is None:
        return getir()
    tazelik = README_TAZELIK if yol.endswith("/readme") else OLCU_TAZELIK
    if (kayit := onbellek.oku(dosya.with_suffix(".txt"), tazelik)) is not None:
        SAYAC["disk"] += 1
        return kayit[0]
    if onbellek.oku(dosya.with_suffix(".yok"), YOK_TAZELIK) is not None:
        SAYAC["disk"] += 1
        raise Taranamadi("GitHub'da yok (önbellek, 1 gün)", None, ag.Http(404))
    try:
        metin = getir()
    except Taranamadi as hata:
        if hata.http.durum == 404:
            onbellek.yaz(dosya.with_suffix(".yok"), "")
        raise
    onbellek.yaz(dosya.with_suffix(".txt"), metin)
    return metin


def rest_bicimi(r: dict) -> dict:
    """GraphQL depo düğümü → REST repo nesnesinin `temel.aday_repodan`'ın okuduğu alanları
    (açık kayıt REST'teki gibi açık konu + açık PR; konular REST gibi abece sırasıyla)."""
    konular = [n["topic"]["name"] for n in (r.get("repositoryTopics") or {}).get("nodes", [])]
    lisans = r.get("licenseInfo")
    return {
        "full_name": r.get("nameWithOwner"),
        "html_url": r.get("url"),
        "description": r.get("description"),
        "stargazers_count": r.get("stargazerCount"),
        "pushed_at": r.get("pushedAt"),
        "created_at": r.get("createdAt"),
        "homepage": r.get("homepageUrl"),
        "archived": r.get("isArchived"),
        "owner": {"type": (r.get("owner") or {}).get("__typename")},
        "license": {"spdx_id": lisans.get("spdxId")} if isinstance(lisans, dict) else None,
        "language": (r.get("primaryLanguage") or {}).get("name"),
        "topics": sorted(konular),
        "open_issues_count": r["issues"]["totalCount"] + r["pullRequests"]["totalCount"],
    }


README_ADLARI = ("README.md", "readme.md", "README.rst", "README")  # REST /readme gibi: ilk bulunan
README_PARCASI = " ".join(
    f'k{i}: object(expression: "HEAD:{ad}") {{ ... on Blob {{ text }} }}'
    for i, ad in enumerate(README_ADLARI)
)
README_TOPLU = 25  # depo: README gövdeleri büyük, istek başına daha az


def sorgu(adlar: Sequence[str], govde: str | None = None) -> str:
    """Adların (`temel.depo_mu`'dan geçmiş) tek GraphQL sorgusu: `r<i>` takma adlı düğümler;
    `govde` verilmezse depo ölçüleri (`ALANLAR`), verilirse o alanlar (README nesneleri)."""
    parcalar = []
    for i, ad in enumerate(adlar):
        sahip, isim = ad.split("/")
        parcalar.append(f"r{i}: repository(owner: {json.dumps(sahip)}, name: {json.dumps(isim)})")
    if govde is not None:
        return "query { " + " ".join(f"{p} {{ {govde} }}" for p in parcalar) + " }"
    dugumler = " ".join(f"{p} {{ ...d }}" for p in parcalar)
    return f"query {{ {dugumler} }} fragment d on Repository {{ {ALANLAR} }}"


def graphql(metin_sorgu: str) -> dict:
    """Tek GraphQL isteği; `data` (kısmi hatada da gelir) ya da boş sözlük (istek düştü)."""
    with ag.sirayla():
        try:
            metin = gh_baglayici.gh(
                "api", "graphql", "-f", f"query={metin_sorgu}", zaman_asimi=ag.ZAMAN_ASIMI
            )
        except (OSError, subprocess.SubprocessError) as hata:  # kısmi hatada `data` yine gelir
            metin = str(getattr(hata, "output", "") or "")
    SAYAC["graphql"] += 1
    try:
        veri = json_oku(metin)["data"]
    except (Taranamadi, *BICIM_HATASI):
        return {}
    return veri if isinstance(veri, dict) else {}


def _toplu_oku(adlar: Sequence[str]) -> dict[str, str]:
    """Depo ölçüleri: ad → REST biçimli JSON metni (düğümü gelmeyen ya da bozuk ad yok)."""
    veri, cikti = graphql(sorgu(adlar)), {}
    for i, ad in enumerate(adlar):
        try:
            cikti[ad] = json.dumps(rest_bicimi(veri[f"r{i}"]), ensure_ascii=False)
        except (*BICIM_HATASI, TypeError):
            continue  # yok (null) ya da biçim dışı: REST yolu okur
    return cikti


def readme_metni(dugum: object) -> str | None:
    """Depo düğümünün README nesnelerinden ilk metin (`README_ADLARI` sırasıyla); yoksa None."""
    if not isinstance(dugum, dict):
        return None
    for i in range(len(README_ADLARI)):
        nesne = dugum.get(f"k{i}")
        if isinstance(nesne, dict) and isinstance(metin := nesne.get("text"), str):
            return metin
    return None


def _eksikler(adlar: Sequence[str], ham: bool) -> list[str]:
    """Diskte tazesi olanlar koşu belleğine konur; kalan adlar döner. Diskte "yok" (404) olan
    dönmez: REST yolu diskten 404'ü yeniden verir."""
    eksik = []
    for ad in dict.fromkeys(a for a in adlar if temel.depo_mu(a)):
        yol = f"repos/{ad}" + ("/readme" if ham else "")
        try:
            onbellek.koy(anahtar(yol, None, ham), kalici(yol, ham, _yok))
        except Taranamadi as hata:
            if hata.http.durum != 404:
                eksik.append(ad)
    return eksik


def _koy(yol: str, ham: bool, metin: str) -> None:
    kalici(yol, ham, lambda: metin)  # diske yazar
    onbellek.koy(anahtar(yol, None, ham), metin)


def onoku(adlar: Sequence[str]) -> None:
    """Depoların ölçüleri koşu belleğine önceden (açıksa): diskte tazesi diskten, kalanı
    `TOPLU`'luk GraphQL istekleriyle; gelen diske de yazılır. Kapalıysa, `gh` yoksa ya da GraphQL
    düşerse hiçbir şey yapmaz (çağıran tek tek REST'le okur)."""
    if KALICI["dizin"] is None or onbellek.DURUM["dizin"] is not None:
        return
    eksik = _eksikler(adlar, False)
    if not ag.kurulu():
        return
    for i in range(0, len(eksik), TOPLU):
        for ad, metin in _toplu_oku(eksik[i : i + TOPLU]).items():
            _koy(f"repos/{ad}", False, metin)


def readme_onoku(adlar: Sequence[str]) -> None:
    """README'ler koşu belleğine önceden (açıksa; `onoku` gibi): `README_TOPLU`'luk GraphQL
    istekleri, ad çeşitleri `README_ADLARI`; hiçbiri bulunmayan (docs/README, README.markdown,
    depo yok) tek tek REST `/readme` yoluna kalır (404 anlamı orada)."""
    if KALICI["dizin"] is None or onbellek.DURUM["dizin"] is not None:
        return
    eksik = _eksikler(adlar, True)
    if not ag.kurulu():
        return
    for i in range(0, len(eksik), README_TOPLU):
        parca = eksik[i : i + README_TOPLU]
        veri = graphql(sorgu(parca, README_PARCASI))
        for j, ad in enumerate(parca):
            if (metin := readme_metni(veri.get(f"r{j}"))) is not None:
                _koy(f"repos/{ad}/readme", True, metin)


def _yok() -> str:
    raise Taranamadi("diskte yok")
