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

from omurga.baglayicilar.surec import calistir
from omurga.cekirdek.turler import BrifOzeti, GovdeMaskelendi, Kart, Onay
from omurga.kurallar.brif import BrifHatasi, toml_blogu
from ortak.maske import maskele

DUZENLEME_ALANLARI = {"lastEditedAt", "editor", "userContentEdits"}
# `dogrula` ruleset'te zorunlu kontrol değilken `--auto` kırmızı dogrula'yı beklemeden birleştirir:
# o güne dek her PR taslak, kendiliğinden birleşme yok. Ruleset bağlanınca (sprint 4'ten önce) True.
DOGRULA_ZORUNLU = False
KONTROL_ISLERI = (
    "kontrol",
    "dogrula",
)  # ölçüt hükmü: kalite ve kapı (pr-komut'un junit'i dogrula'da)
BEKLEME_TURU, BEKLEME_SN = 60, 20.0  # en çok ≈ 20 dk
SHA = re.compile(r"[0-9a-f]{40}")
ARAMA_TAVANI = 1000  # `gh issue list --limit`; tavana değen arama kart kaybetmesin diye hata
ONAY = re.compile(r"onay(\s+[a-z0-9]{1,2})?[.!?]*")  # O-06: harf ve sondaki noktalama gözetilmez
BRIF_OZET = re.compile(r"brif-ozet: ([0-9a-f]{64})")  # müdürün yorumu; tam eşleşme, önek yok
SORGU = """query($sahip: String!, $ad: String!, $no: Int!) { repository(owner: $sahip, name: $ad) {
issue(number: $no) { number title body state createdAt lastEditedAt author { login }
parent { number }
labels(first: 100) { nodes { name } }
comments(last: 100) { nodes { author { login } createdAt lastEditedAt body
editor { login } userContentEdits(first: 1) { totalCount } } }
timelineItems(last: 100, itemTypes: [LABELED_EVENT]) {
nodes { ... on LabeledEvent { createdAt label { name } } } } } } }"""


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
        veri = json.loads(self._gh("issue", "view", str(no), "--json", "title"))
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
        return kart_coz(json.loads(gh("api", "graphql", *arg))["data"]["repository"]["issue"])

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

    def pr_ac(self, no: int, *, taslak: bool) -> str:
        """`is/<no>` dalının PR'ı (varsa o); taslak değilse kendiliğinden birleşir. Mac'te (önek)
        ve `dogrula` zorunlu olana dek istenen birleşme taslağa düşer (kapalı)."""
        taslak = taslak or bool(self.onek) or not DOGRULA_ZORUNLU
        if (var := self._pr(no)) is not None:
            url = var["url"]
        else:
            arg = [
                "--head",
                f"is/{no}",
                "--base",
                self.taban,
                "--title",
                f"{self.onek} #{no}".strip(),
            ]
            url = self._yaz(no, "pr", "create", *arg, *["--draft"] * taslak, metin=f"#{no}").strip()
        if not taslak:
            self._gh("pr", "merge", url, "--auto", "--merge")
        return url

    def kontrol_sonucu(self, no: int) -> tuple[int, str]:
        """Ölçütlerin kodu yalnız GitHub koşucusunda koşar (`kontrol` pr-komut); burada yalnız hüküm
        okunur: PR yoksa taslak açılır, baş commit'te `kontrol` ve `dogrula` bitene dek beklenir.
        İkisi de `success` değilse, sonuç okunamazsa ya da süre dolarsa kırmızı (kapalı)."""
        self.pr_ac(no, taslak=True)
        sha = str((self._pr(no) or {}).get("headRefOid", ""))
        if not SHA.fullmatch(sha):
            return 1, f"PR baş commit'i okunamadı: {sha!r}"
        for _ in range(BEKLEME_TURU):
            isler = self._isler(sha)
            if all(isler.get(ad, {}).get("status") == "completed" for ad in KONTROL_ISLERI):
                sonuc = {ad: isler[ad].get("conclusion") for ad in KONTROL_ISLERI}
                kod = 0 if set(sonuc.values()) == {"success"} else 1
                return kod, f"{sonuc} {isler['dogrula'].get('html_url', '')}"
            time.sleep(BEKLEME_SN)
        return 1, f"süre doldu: {KONTROL_ISLERI} bitmedi ({sha})"

    def _isler(self, sha: str) -> dict[str, dict]:
        """Commit'in iş sonuçları adla; aynı ad birden çoksa en yenisi."""
        veri = json.loads(gh("api", f"repos/{self.repo}/commits/{sha}/check-runs?per_page=100"))
        return {r["name"]: r for r in reversed(veri.get("check_runs", []))}

    def _pr(self, no: int) -> dict | None:
        """Kartın açık `is/<no>` PR'ı (url, baş commit) ya da None."""
        arg = ("--head", f"is/{no}", "--state", "open", "--json", "url,headRefOid")
        bulunan = json.loads(self._gh("pr", "list", *arg))
        return bulunan[0] if bulunan else None

    def ara(self, etiket: str) -> list[Kart]:
        """Etiketi taşıyan açık kartlar (önek doluysa yalnız önekliler)."""
        arg = ("--state", "open", f"--label={etiket}", "--json", "number")
        bulunan = json.loads(self._gh("issue", "list", *arg, "--limit", str(ARAMA_TAVANI)))
        if len(bulunan) >= ARAMA_TAVANI:
            raise RuntimeError(f"{etiket}: {ARAMA_TAVANI}+ kart, liste kesilir (sessiz kayıp yok)")
        nolar = [k["number"] for k in bulunan]
        return [k for k in map(self.oku, nolar) if k.baslik.startswith(self.onek)]

    def pr_var(self, no: int) -> bool:
        """Kartın açık `is/<no>` PR'ı var mı."""
        return self._pr(no) is not None
