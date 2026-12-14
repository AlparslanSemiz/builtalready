"""GitHub bağdaştırıcısı: `gh` çağrısı yalnız buradan geçer (omurga §2; `omurga/test_saflik.py`).
`KartDeposu` ve `KartAramasi` portlarını uygular; GitHub'ın verisini yapılı `Kart`'a çevirir (kural
katmanı serbest metin görmez). Mac'te (önek dolu) yalnız `[deneme]` başlıklı kartlara yazar, PR hep
taslaktır (alanlar/omurga-mvp.md §3 (a), prototip S5)."""

import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from omurga.baglayicilar.surec import calistir
from omurga.cekirdek.turler import BrifOzeti, GovdeMaskelendi, Kart, Onay, PrReddi
from omurga.kurallar.brif import BrifHatasi, toml_blogu
from ortak.maske import maskele

DUZENLEME_ALANLARI = {"lastEditedAt", "editor", "userContentEdits"}
# `dogrula` ruleset'te zorunlu kontrol değilken `--auto` kırmızı dogrula'yı beklemeden birleştirir:
# o güne dek her PR taslak, kendiliğinden birleşme yok. Ruleset bağlanınca (sprint 4'ten önce) True.
DOGRULA_ZORUNLU = False
# ölçüt hükmü: kalite ve kapı (pr-komut'un junit'i dogrula'da)
KONTROL_ISLERI = ("kontrol", "dogrula")  # fmt: skip
BEKLEME_TURU, BEKLEME_SN = 60, 20.0  # en çok ≈ 20 dk
ESLEME_TURU, ESLEME_SN = 6, 5.0  # PR başının itmeye yetişmesi: en çok ≈ 25 sn
ARAMA_TAVANI = 1000  # `gh issue list --limit`; tavana değen arama kart kaybetmesin diye hata
ONAY = re.compile(r"onay(\s+[a-z0-9]{1,2})?[.!?]*")  # O-06: harf ve sondaki noktalama gözetilmez
BRIF_OZET = re.compile(r"brif-ozet: ([0-9a-f]{64})")  # müdürün yorumu; tam eşleşme, önek yok
SORGU = """query($sahip: String!, $ad: String!, $no: Int!) { repository(owner: $sahip, name: $ad) {
issue(number: $no) { number title body state createdAt lastEditedAt author { login }
parent { number } subIssues(first: 50) { nodes { number state } }
labels(first: 100) { nodes { name } }
comments(last: 100) { nodes { author { login } createdAt lastEditedAt body
editor { login } userContentEdits(first: 1) { totalCount } } }
timelineItems(last: 100, itemTypes: [LABELED_EVENT]) {
nodes { ... on LabeledEvent { createdAt label { name } } } } } } }"""


def yanit_coz(metin: str) -> Any:
    """`gh` JSON yanıtı → dict ya da liste; başka biçim hata (kapalı düşer)."""
    veri = json.loads(metin)
    if not isinstance(veri, dict | list):
        raise TypeError(f"gh yanıtı biçim dışı: {type(veri).__name__}")
    return veri


def pr_coz(metin: str, sahip: str) -> dict | None:
    """`gh pr list --head is/<no>` yanıtı → tek PR ya da None. Dal adıyla arama başka depodan (fork)
    gelen aynı adlı PR'ı da bulur: yalnız aynı depodan (`isCrossRepository` false, sahip eşit) tek
    aday kabul; fork ya da birden çok aday ret (`PrReddi`)."""
    adaylar = yanit_coz(metin)
    if not isinstance(adaylar, list) or len(adaylar) > 1:
        raise PrReddi(f"PR aranırken birden çok aday ya da biçim dışı yanıt: {len(adaylar)}")
    if not adaylar:
        return None
    pr = adaylar[0]
    sahibi = (pr.get("headRepositoryOwner") or {}).get("login")
    if pr.get("isCrossRepository") is not False or sahibi != sahip:
        raise PrReddi(f"PR başka depodan (fork ya da sahip {sahibi!r}): {pr.get('url')}")
    return pr


def isler_coz(metin: str) -> dict[str, dict]:
    """check-runs yanıtı → {iş adı: iş}; aynı ad birden çoksa en yenisi; ad ya da durum dizge
    değilse ValueError (kapalı düşer)."""
    veri = yanit_coz(metin)
    kosular = veri.get("check_runs") if isinstance(veri, dict) else None
    if not isinstance(kosular, list) or not all(
        isinstance(r, dict) and isinstance(r.get("name"), str) and isinstance(r.get("status"), str)
        for r in kosular
    ):
        raise ValueError("check-runs yanıtı biçim dışı")
    return {r["name"]: r for r in reversed(kosular)}


def repo(ayar):
    """Şirket reposunun `sahip/ad` adı; `ayar` omurga/ayar.toml'un içeriğidir."""
    return f"{ayar['sahip']}/{ayar['repo']}"


def kurulu():
    """`gh` bu makinede kurulu mu."""
    return shutil.which("gh") is not None


def gh(*arg, zaman_asimi=None, girdi=None):
    """gh'yi kabuksuz, liste argümanıyla çalıştırır, stdout döndürür."""
    return calistir(["gh", *arg], zaman_asimi, girdi)


class YazmaYasak(PermissionError):
    """Kartın başlığı yazma önekini taşımıyor ya da Mac'te kendiliğinden birleşme istendi."""


def _izinli_yollar(govde: str) -> tuple[str, ...]:
    """Gövdedeki TOML bloğunun `izinli_yollar`'ı; okunamazsa boş (kapsam yok sayılır)."""
    try:
        yollar = toml_blogu(govde).get("izinli_yollar")
    except BrifHatasi:
        return ()
    if not isinstance(yollar, list) or not all(isinstance(y, str) for y in yollar):
        return ()
    return tuple(yollar)


def _son_an(olaylar: list[dict], onek: str) -> datetime | None:
    """Adı `onek` ile başlayan son etiket olayının anı (silinmiş etiket sayılmaz)."""
    anlar = [
        o["createdAt"] for o in olaylar if (o.get("label") or {}).get("name", "").startswith(onek)
    ]
    return datetime.fromisoformat(max(anlar)) if anlar else None


def _onay(yorum: dict) -> Onay:
    """Yorum → `Onay`: silinmiş yazar boş ad; düzenleme anı, düzenleyen ya da düzenleme geçmişinden
    biri varsa ya da bu alanlar yanıtta yoksa (okunamadı) düzenlenmiş sayılır (kapalı)."""
    duzenleme = (yorum.get("userContentEdits") or {}).get("totalCount", 0)
    okunamadi = not yorum.keys() >= DUZENLEME_ALANLARI
    duzenlendi = okunamadi or bool(yorum.get("lastEditedAt") or yorum.get("editor") or duzenleme)
    yazar = (yorum.get("author") or {}).get("login") or ""
    return Onay(yazar, datetime.fromisoformat(yorum["createdAt"]), duzenlendi)


def _ozetler(yorumlar: list[dict]) -> tuple[BrifOzeti, ...]:
    """`brif-ozet: <sha256>` yorumları; `onay` ile aynı ayıklama (yazar, an, düzenlendi)."""
    eslesen = [(y, m) for y in yorumlar if (m := BRIF_OZET.fullmatch(y["body"].strip()))]
    return tuple(BrifOzeti(**_onay(y).__dict__, deger=m[1]) for y, m in eslesen)


def kart_coz(issue: dict) -> Kart:
    """GraphQL `issue` düğümü → `Kart`. Yalnız `onay` ve `brif-ozet` yorumları yapılı taşınır;
    sayılır mı kararı kural katmanında (`guven`). Durum alanı yoksa kart kapalı sayılır."""
    yorumlar = issue["comments"]["nodes"]
    olaylar = issue["timelineItems"]["nodes"]
    duzenleme = issue.get("lastEditedAt")
    return Kart(
        no=issue["number"],
        baslik=issue["title"],
        yazar=(issue.get("author") or {}).get("login", ""),
        izinli_yollar=_izinli_yollar(issue["body"]),
        onaylar=tuple(_onay(y) for y in yorumlar if ONAY.fullmatch(y["body"].strip().casefold())),
        son_duzenleme=datetime.fromisoformat(duzenleme) if duzenleme else None,
        govde=issue["body"],
        etiketler=tuple(sorted(e["name"] for e in issue["labels"]["nodes"])),
        ebeveyn=(issue.get("parent") or {}).get("number"),
        durum_zamani=_son_an(olaylar, "durum:"),
        yukseltme_zamani=_son_an(olaylar, "yukseltme:"),
        acik=issue.get("state") == "OPEN",
        acilis=datetime.fromisoformat(issue["createdAt"]) if issue.get("createdAt") else None,
        brif_ozetleri=_ozetler(yorumlar),
        altlar=tuple(
            (a["number"], a.get("state") == "OPEN")
            for a in (issue.get("subIssues") or {}).get("nodes", [])
        ),
    )


@dataclass(frozen=True)
class GitHubKartlari:
    """İş kartları `gh` ile. `onek` doluysa (Mac) yalnız o önekli kartlara yazar, yorumu önekler
    (sahte `onay` olamaz), kendiliğinden birleşme istemez; boşsa sınır yok (bedesten, sprint 3).
    GitHub'a giden her serbest metin tek noktadan (`_yaz`) maskeden geçer (`ortak/maske.py`)."""

    repo: str
    sahip: str
    onek: str = "[deneme]"
    maske: Callable[[str], str] = maskele
    taban: str = "main"  # PR'ın birleşeceği dal (gösterim tabanı `deneme/…`, Sprint 2.5 B)

    def _gh(self, *arg: str, girdi: str | None = None) -> str:
        """Bu repoda `gh`: alt komut, `-R repo`, sonra argümanlar."""
        return gh(*arg[:2], "-R", self.repo, *arg[2:], girdi=girdi)

    def _yazilabilir(self, no: int) -> None:
        """Yazmadan önce başlık öneki."""
        veri = yanit_coz(self._gh("issue", "view", str(no), "--json", "title"))
        if not veri["title"].startswith(self.onek):
            raise YazmaYasak(f"#{no} başlığı {self.onek!r} ile başlamıyor")

    def _yaz(self, no: int, *arg: str, metin: str) -> str:
        """Serbest metinli her yazımın tek noktası: önek denetimi, maske, gövde stdin'den. Maske
        gövdeyi değiştirirse `brif-ozet` tutmaz: kart kapalı düşer."""
        self._yazilabilir(no)
        return self._gh(*arg, "--body-file", "-", girdi=self.maske(metin))

    def oku(self, no: int) -> Kart:
        """Kartı tek GraphQL sorgusuyla okur."""
        sahip, ad = self.repo.split("/")
        arg = ("-f", f"query={SORGU}", "-f", f"sahip={sahip}", "-f", f"ad={ad}", "-F", f"no={no}")
        return kart_coz(yanit_coz(gh("api", "graphql", *arg))["data"]["repository"]["issue"])

    def yorum(self, no: int, metin: str) -> None:
        """Önekli yorum; `@` anması kırılır (bildirim yalnız atamayla)."""
        govde = f"**{self.onek}** {metin}" if self.onek else metin
        self._yaz(no, "issue", "comment", str(no), metin=govde.replace("@", "@\u200b"))

    def govde_yaz(self, no: int, metin: str) -> None:
        """Kartın gövdesini yazar."""
        self._yaz(no, "issue", "edit", str(no), metin=metin)

    def etiketle(
        self, no: int, ekle: tuple[str, ...], kaldir: tuple[str, ...] = (), *, ata: bool = False
    ) -> None:
        """Etiket ekler ve kaldırır; `ata` ise Alp atanır (GitHub Mobile). Kararı akış verir
        (`kurallar.bildirim.alp_bildirimi`); bağdaştırıcı karar vermez."""
        self._yazilabilir(no)
        arg = [f"--add-label={e}" for e in ekle] + [f"--remove-label={e}" for e in kaldir]
        self._gh("issue", "edit", str(no), *arg, *[f"--add-assignee={self.sahip}"] * ata)

    def alt_kart_ac(self, ebeveyn: int, govde: str) -> int:
        """Ebeveyne GitHub alt kart bağıyla bağlı kart açar; maske gövdeyi değiştirecekse açmaz
        (`brif-ozet` maskesiz gövdenin özetidir, kart sessizce kapalı düşerdi)."""
        if self.maske(govde) != govde:
            raise GovdeMaskelendi("maske gövdeyi değiştirdi (sır benzeri dizge)")
        bag = ("--title", f"{self.onek} alt iş #{ebeveyn}".strip(), "--parent", str(ebeveyn))
        url = self._yaz(ebeveyn, "issue", "create", *bag, metin=govde)
        return int(url.strip().rsplit("/", 1)[-1])

    def ozet_yaz(self, no: int, ozet: str) -> None:
        """Müdürün `brif-ozet` yorumu, öneksiz (tam eşleşme). Sayılması kimliğe bağlıdır (`guven`):
        yalnız müdürden ve kimlik ayrımından sonra; ana ayarda ayrım yok, tek kimlikte ayrım ret."""
        self._yaz(no, "issue", "comment", str(no), metin=f"brif-ozet: {ozet}")

    def pr_ac(self, no: int, sha: str, *, taslak: bool) -> str:
        """`is/<no>` dalının PR'ı (varsa o); baş commit'i incelenen `sha` değilse `PrReddi`. Taslak
        değilse yalnız o commit kendiliğinden birleşir (`--match-head-commit`). Mac'te (önek) ve
        `dogrula` zorunlu olana dek istenen birleşme taslağa düşer (kapalı)."""
        taslak = taslak or bool(self.onek) or not DOGRULA_ZORUNLU
        if self._pr(no) is None:
            baslik = f"{self.onek} #{no}".strip()
            bas = ("--head", f"is/{no}", "--base", self.taban, "--title", baslik)
            metin = f"Kart: #{no}\nİncelenen commit: {sha}"
            self._yaz(no, "pr", "create", *bas, *["--draft"] * taslak, metin=metin)
        pr = self._basi(no, sha)
        if not taslak:
            self._gh("pr", "merge", pr["url"], "--auto", "--merge", "--match-head-commit", sha)
        return pr["url"]

    def _basi(self, no: int, sha: str) -> dict:
        """PR'ın başı `sha` olana dek kısa bekler (itmeden sonra GitHub PR'ı birkaç saniyede
        günceller, H15); olmazsa `PrReddi` (başka itme ya da PR yok: hüküm geçersiz)."""
        for tur in range(ESLEME_TURU):
            if (pr := self._pr(no)) is not None and pr.get("headRefOid") == sha:
                return pr
            if tur + 1 < ESLEME_TURU:
                time.sleep(ESLEME_SN)
        raise PrReddi(f"PR başı {(pr or {}).get('headRefOid')!r}, incelenen {sha}: hüküm geçersiz")

    def pr_ozet(self, no: int, metin: str) -> None:
        """PR açıklaması: kart bağlantısı ve hüküm özeti (maskeli, tek yazma noktası)."""
        if (pr := self._pr(no)) is not None:
            self._yaz(no, "pr", "edit", pr["url"], metin=f"Kart: #{no}\n\n{metin}")

    def kontrol_sonucu(self, no: int, sha: str) -> tuple[int, str]:
        """Ölçütlerin kodu yalnız GitHub koşucusunda koşar (`kontrol` pr-komut); burada yalnız `sha`
        commit'inin `kontrol` ve `dogrula` hükmü okunur. PR'ın başı `sha` değilse, ikisi `success`
        değilse, sonuç okunamazsa ya da süre dolarsa kırmızı (kapalı)."""
        try:
            self._basi(no, sha)
        except PrReddi as hata:
            return 1, f"RET: {hata}"
        for _ in range(BEKLEME_TURU):
            isler = isler_coz(gh("api", f"repos/{self.repo}/commits/{sha}/check-runs?per_page=100"))
            if all(isler.get(ad, {}).get("status") == "completed" for ad in KONTROL_ISLERI):
                sonuc = {ad: isler[ad].get("conclusion") for ad in KONTROL_ISLERI}
                kod = 0 if set(sonuc.values()) == {"success"} else 1
                return kod, f"{sonuc} {isler['dogrula'].get('html_url', '')}"
            time.sleep(BEKLEME_SN)
        return 1, f"süre doldu: {KONTROL_ISLERI} bitmedi ({sha})"

    def _pr(self, no: int, durum: str = "open") -> dict | None:
        """Kartın `is/<no>` PR'ı ya da None; yalnız aynı depodan tek aday (`pr_coz`)."""
        alanlar = "url,headRefOid,mergeCommit,isCrossRepository,headRepositoryOwner"
        arg = ("--head", f"is/{no}", "--state", durum, "--json", alanlar)
        return pr_coz(self._gh("pr", "list", *arg), self.repo.split("/")[0])

    def birlesme(self, no: int) -> str | None:
        """Kartın birleşmiş `is/<no>` PR'ının birleşme commit'i ya da None."""
        return ((self._pr(no, "merged") or {}).get("mergeCommit") or {}).get("oid")

    def kapat(self, no: int) -> None:
        """Kartı tamamlandı olarak kapatır (önek denetimiyle)."""
        self._yazilabilir(no)
        self._gh("issue", "close", str(no), "--reason", "completed")

    def ara(self, etiket: str) -> list[Kart]:
        """Etiketi taşıyan açık kartlar (önek doluysa yalnız önekliler)."""
        arg = ("--state", "open", f"--label={etiket}", "--json", "number")
        bulunan = yanit_coz(self._gh("issue", "list", *arg, "--limit", str(ARAMA_TAVANI)))
        if len(bulunan) >= ARAMA_TAVANI:
            raise RuntimeError(f"{etiket}: {ARAMA_TAVANI}+ kart, liste kesilir (sessiz kayıp yok)")
        nolar = [k["number"] for k in bulunan]
        return [k for k in map(self.oku, nolar) if k.baslik.startswith(self.onek)]

    def pr_var(self, no: int) -> bool:
        """Kartın açık `is/<no>` PR'ı var mı."""
        return self._pr(no) is not None
