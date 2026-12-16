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

from omurga.kesif import onbellek
from omurga.kesif._dis import BICIM_HATASI, Taranamadi, ag, gh_baglayici, json_oku
from omurga.kesif.kurallar import temel

GUN = 24 * 3600
OLCU_TAZELIK, README_TAZELIK, YOK_TAZELIK = 7 * GUN, 30 * GUN, GUN  # saniye
TOPLU = 50  # depo: bir GraphQL isteği (≈ 1 puan)
DISK_AZAMI = 50 * 1024 * 1024  # bayt: açılışta budanır (en eskiden)
DEPO = re.compile(r"repos/([\w.-]+/[\w.-]+)(/readme)?")
ALANLAR = (
    "nameWithOwner url description stargazerCount pushedAt isArchived owner { __typename } "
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
        "archived": r.get("isArchived"),
        "owner": {"type": (r.get("owner") or {}).get("__typename")},
        "license": {"spdx_id": lisans.get("spdxId")} if isinstance(lisans, dict) else None,
        "language": (r.get("primaryLanguage") or {}).get("name"),
        "topics": sorted(konular),
        "open_issues_count": r["issues"]["totalCount"] + r["pullRequests"]["totalCount"],
    }


def sorgu(adlar: Sequence[str]) -> str:
    """Adların (`temel.depo_mu`'dan geçmiş) tek GraphQL sorgusu: `r<i>` takma adlı düğümler."""
    parcalar = []
    for i, ad in enumerate(adlar):
        sahip, isim = ad.split("/")
        parcalar.append(f"r{i}: repository(owner: {json.dumps(sahip)}, name: {json.dumps(isim)})")
    govde = " ".join(f"{p} {{ ...d }}" for p in parcalar)
    return f"query {{ {govde} }} fragment d on Repository {{ {ALANLAR} }}"


def _toplu_oku(adlar: Sequence[str]) -> dict[str, str]:
    """Tek GraphQL isteği: ad → REST biçimli JSON metni (düğümü gelmeyen ya da bozuk ad yok)."""
    with ag.sirayla():
        try:
            metin = gh_baglayici.gh(
                "api", "graphql", "-f", f"query={sorgu(adlar)}", zaman_asimi=ag.ZAMAN_ASIMI
            )
        except (OSError, subprocess.SubprocessError) as hata:  # kısmi hatada `data` yine gelir
            metin = str(getattr(hata, "output", "") or "")
    SAYAC["graphql"] += 1
    try:
        veri = json_oku(metin)["data"]
    except (Taranamadi, *BICIM_HATASI):
        return {}
    cikti = {}
    for i, ad in enumerate(adlar):
        try:
            cikti[ad] = json.dumps(rest_bicimi(veri[f"r{i}"]), ensure_ascii=False)
        except (*BICIM_HATASI, TypeError):
            continue  # yok (null) ya da biçim dışı: REST yolu okur
    return cikti


def onoku(adlar: Sequence[str]) -> None:
    """Depoların ölçüleri koşu belleğine önceden (açıksa): diskte tazesi diskten, kalanı
    `TOPLU`'luk GraphQL istekleriyle; gelen diske de yazılır. Kapalıysa, `gh` yoksa ya da GraphQL
    düşerse hiçbir şey yapmaz (çağıran tek tek REST'le okur)."""
    if KALICI["dizin"] is None or onbellek.DURUM["dizin"] is not None:
        return
    eksik = []
    for ad in dict.fromkeys(a for a in adlar if temel.depo_mu(a)):
        try:
            onbellek.koy(anahtar(f"repos/{ad}", None, False), kalici(f"repos/{ad}", False, _yok))
        except Taranamadi as hata:
            if hata.http.durum != 404:  # diskte "yok" olan: REST yolu diskten 404'ü yeniden verir
                eksik.append(ad)
    if not ag.kurulu():
        return
    for i in range(0, len(eksik), TOPLU):
        for ad, metin in _toplu_oku(eksik[i : i + TOPLU]).items():
            kalici(f"repos/{ad}", False, lambda m=metin: m)  # diske yazar
            onbellek.koy(anahtar(f"repos/{ad}", None, False), metin)


def _yok() -> str:
    raise Taranamadi("diskte yok")
