"""GitHub bağdaştırıcısı: `gh` çağrısı yalnız buradan geçer (omurga §2; `omurga/test_saflik.py`).
`KartDeposu` ve `KartAramasi` portlarını uygular; yanıtları `github_coz` (güven sınırı) yapılı
`Kart`'a ve PR verisine çevirir (kural katmanı serbest metin görmez). Mac'te (önek dolu) yalnız
`[deneme]` başlıklı kartlara yazar, PR hep taslaktır (alanlar/omurga-mvp.md §3 (a), prototip S5)."""

import json
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass

from omurga.baglayicilar.github_coz import (
    AJAN,
    SORGU,
    isler_coz,
    kart_coz,
    notlar_coz,
    pr_coz,
    yanit_coz,
)
from omurga.baglayicilar.surec import Hata, calistir
from omurga.cekirdek.turler import GovdeMaskelendi, Kart, PrReddi
from ortak.maske import maskele

# `dogrula` ruleset'te zorunlu kontrol değilken `--auto` kırmızı dogrula'yı beklemeden birleştirir:
# o güne dek her PR taslak, kendiliğinden birleşme yok. Ruleset bağlanınca (sprint 4'ten önce) True.
DOGRULA_ZORUNLU = False
KONTROL_ISLERI = ("kontrol", "dogrula")  # ölçüt hükmü: kalite ve kapı (pr-komut junit'i dogrula'da)
BEKLEME_TURU, BEKLEME_SN = 60, 20.0  # en çok ≈ 20 dk
ESLEME_TURU, ESLEME_SN = 6, 5.0  # PR başının itmeye yetişmesi: en çok ≈ 25 sn
ARAMA_TAVANI = 1000  # `gh issue list --limit`; tavana değen arama kart kaybetmesin diye hata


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
        """Ajan önekli yorum (`**lonca [deneme]**`); `@` anması kırılır (bildirim atamayla)."""
        govde = f"**{' '.join(filter(None, (AJAN, self.onek)))}** {metin}"
        self._yaz(no, "issue", "comment", str(no), metin=govde.replace("@", "@\u200b"))

    def govde_yaz(self, no: int, metin: str) -> None:
        """Kartın gövdesini yazar."""
        self._yaz(no, "issue", "edit", str(no), metin=metin)

    def etiketle(
        self, no: int, ekle: tuple[str, ...], kaldir: tuple[str, ...] = (), *, ata: bool = False
    ) -> None:
        """Etiket ekler ve kaldırır; `ata` ise Alp atanır (karar akışta, `alp_bildirimi`)."""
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

    def pr_ozet(self, no: int, sha: str, metin: str) -> None:
        """PR açıklaması insan içindir: kart, hükmedilen commit ve hüküm özeti. Karar kaynağı
        değildir (açıklamayı yazabilen değiştirebilir); birleşmeyi müdürün karttaki `geçti` yorumu
        hükmedilmiş kılar (`guven.hukmedilen`)."""
        if (pr := self._pr(no)) is not None:
            govde = f"Kart: #{no}\nHükmedilen commit: {sha}\n\n{metin}"
            self._yaz(no, "pr", "edit", pr["url"], metin=govde)

    def kontrol_sonucu(self, no: int, sha: str) -> tuple[int, str]:
        """Ölçütlerin kodu yalnız GitHub koşucusunda koşar (`kontrol` pr-komut); burada yalnız `sha`
        commit'inin, GitHub Actions uygulamasının yazdığı `kontrol` ve `dogrula` hükmü okunur
        (`isler_coz`). PR'ın başı `sha` değilse, ikisi `success` değilse, aynı adlı koşular
        çelişiyorsa, sonuç okunamazsa ya da süre dolarsa kırmızı (kapalı)."""
        try:
            self._basi(no, sha)
        except PrReddi as hata:
            return 1, f"RET: {hata}"
        for _ in range(BEKLEME_TURU):
            isler = isler_coz(gh("api", f"repos/{self.repo}/commits/{sha}/check-runs?per_page=100"))
            if all(isler.get(ad, {}).get("status") == "completed" for ad in KONTROL_ISLERI):
                return self._kapi_metni(isler)
            time.sleep(BEKLEME_SN)
        return 1, f"süre doldu: {KONTROL_ISLERI} bitmedi ({sha})"

    def _kapi_metni(self, isler: dict[str, dict]) -> tuple[int, str]:
        """(kod, düz metin): `kontrol ✓ · dogrula ✗ failure · koşu: <url>`; kırmızıda koşu linki
        kırmızı işlerin (3.12: `kontrol` kırmızısında `dogrula`'nın değil, kendisinin) ve
        `dogrula`'nın `kapı` notları (kırılan test ve assert satırı) güvenilmeyen işaretli,
        kırpılmış düz kod olarak eklenir (`notlar_coz`): metin PR kodundan gelir, karta ve işçiye
        gider. Not yoksa (`kontrol` kırmızısı, `dogrula`'nın iş akışı adımı) bu açıkça yazılır."""
        sonuc = {ad: isler[ad].get("conclusion") for ad in KONTROL_ISLERI}
        satir = [f"{ad} ✓" if c == "success" else f"{ad} ✗ {c}" for ad, c in sonuc.items()]
        kirmizi = [ad for ad, c in sonuc.items() if c != "success"]
        linkler = dict.fromkeys(isler[ad].get("html_url", "") for ad in kirmizi or ["dogrula"])
        satir.append(f"koşu: {' '.join(linkler)}")
        if not kirmizi:
            return 0, " · ".join(satir)
        yol = f"repos/{self.repo}/check-runs/{isler['dogrula'].get('id')}/annotations"
        satir += notlar_coz(gh("api", yol)) or ["kapı notu yok: neden yalnız koşu günlüğünde"]
        return 1, " · ".join(satir)

    def _pr(self, no: int, durum: str = "open") -> dict | None:
        """Kartın `is/<no>` PR'ı ya da None; yalnız aynı depodan tek aday (`pr_coz`)."""
        alanlar = "url,headRefOid,mergeCommit,isCrossRepository,headRepositoryOwner"
        arg = ("--head", f"is/{no}", "--state", durum, "--json", alanlar)
        return pr_coz(self._gh("pr", "list", *arg), self.repo.split("/")[0])

    def birlesme(self, no: int) -> tuple[str, str] | None:
        """Kartın birleşmiş `is/<no>` PR'ı: (birleşme commit'i, birleşen baş) ya da None. Baş
        hükmedilmiş mi kararı akışta (`dagit`, `guven.hukmedilen`); bağdaştırıcı karar vermez."""
        if (pr := self._pr(no, "merged")) is None:
            return None
        return (pr.get("mergeCommit") or {}).get("oid") or "", pr.get("headRefOid") or ""

    def kapat(self, no: int, *, tamamlandi: bool = True) -> None:
        """Kartı tamamlandı ya da (tamamlanmayan iş) planlanmadı olarak kapatır (önek denetimli)."""
        self._yazilabilir(no)
        neden = "completed" if tamamlandi else "not planned"
        self._gh("issue", "close", str(no), "--reason", neden)

    def kabul_tasi(self, no: int, eski: str, yeni: str) -> str:
        """3.6: tabanda `eski`'yi `yeni`'ye taşıyan tek commit'li `kabul/<no>` dalı ve PR'ı, linki.
        İşçi dalı değil (`dogrula` koşmaz, `kontrol` koşar); yerel kopya yok (Git veri API'si, `gh`
        kimliği). Birleşme işçi PR'ıyla aynı kural: Mac'te ve `dogrula` zorunlu olana dek taslak.
        `eski` tabanda dosya değilse, `yeni` varsa ya da `gh` hata verirse (dal var) `PrReddi`."""
        self._yazilabilir(no)
        try:
            return self._tasi(no, eski, yeni)
        except (Hata, ValueError, KeyError, TypeError) as hata:
            raise PrReddi(f"kabul testi taşınamadı: {hata}") from hata

    def _tasi(self, no: int, eski: str, yeni: str) -> str:
        api = f"repos/{self.repo}"
        taban = yanit_coz(gh("api", f"{api}/commits/{self.taban}"))
        commit, agac = taban["sha"], taban["commit"]["tree"]["sha"]
        dosyalar: dict[str, dict] = {}
        for dizin in dict.fromkeys(y.rsplit("/", 1)[0] for y in (eski, yeni)):
            liste = yanit_coz(gh("api", f"{api}/contents/{dizin}?ref={commit}"))
            dosyalar |= {d["path"]: d for d in liste}
        if dosyalar.get(eski, {}).get("type") != "file" or yeni in dosyalar:
            raise PrReddi(f"tabanda {eski} dosya değil ya da {yeni} zaten var")
        ogeler = ((yeni, dosyalar[eski]["sha"]), (eski, None))  # sha None: git'te silme
        tree = [{"path": y, "mode": "100644", "type": "blob", "sha": s} for y, s in ogeler]
        yeni_agac = self._post(f"{api}/git/trees", {"base_tree": agac, "tree": tree})["sha"]
        mesaj = f"kabul testi kalıcı alana: {eski} → {yeni} (kart #{no})"
        govde = {"message": mesaj, "tree": yeni_agac, "parents": [commit]}
        yeni_commit = self._post(f"{api}/git/commits", govde)["sha"]
        self._post(f"{api}/git/refs", {"ref": f"refs/heads/kabul/{no}", "sha": yeni_commit})
        taslak = bool(self.onek) or not DOGRULA_ZORUNLU
        baslik = f"{self.onek} kabul #{no}".strip()
        bas = ("--head", f"kabul/{no}", "--base", self.taban, "--title", baslik)
        url = self._yaz(no, "pr", "create", *bas, *["--draft"] * taslak, metin=mesaj).strip()
        if not taslak:
            self._gh("pr", "merge", url, "--auto", "--merge", "--match-head-commit", yeni_commit)
        return url

    def _post(self, yol: str, govde: dict) -> dict:
        """Git veri API'sine JSON gövdeli POST (gövde stdin'den)."""
        return yanit_coz(gh("api", "-X", "POST", yol, "--input", "-", girdi=json.dumps(govde)))

    def ara(self, etiket: str) -> list[Kart]:
        """Etiketi taşıyan açık kartlar (önek doluysa yalnız önekliler)."""
        arg = ("--state", "open", f"--label={etiket}", "--json", "number")
        bulunan = yanit_coz(self._gh("issue", "list", *arg, "--limit", str(ARAMA_TAVANI)))
        if len(bulunan) >= ARAMA_TAVANI:
            raise RuntimeError(f"{etiket}: {ARAMA_TAVANI}+ kart, liste kesilir (sessiz kayıp yok)")
        return [k for n in bulunan if (k := self.oku(n["number"])).baslik.startswith(self.onek)]

    def pr_var(self, no: int) -> bool:
        """Kartın açık `is/<no>` PR'ı var mı."""
        return self._pr(no) is not None
