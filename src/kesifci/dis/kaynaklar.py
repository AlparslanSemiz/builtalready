"""Kaynak veri tabanı (`omurga/kaynaklar.toml`; I-361): yükleme, şema denetimi, kayıt eşleme ve
bakım vadesi. Alan, tür ve izinli değerler `omurga/sema/kaynaklar.json`'da (I-375); burada yalnız
şemanın söyleyemediği çapraz kurallar (yineleme, repo içi dosya, awesome için GitHub adresi).
`kesifci kaynak vade [--bugun YYYY-AA-GG] [--alan BIRIM]`: bakış sıklığı dolan
kayıtları listeler (keşif işinin girdisi); kendi yazdığımız parçalar (`[[yazilan]]`, I-366) da
"daha iyisi çıktı mı" diye listelenir (omurga kolunun işidir)."""

import os
import re
import urllib.parse

from kesifci.dis.dosya import toml_oku

YOL = "kaynaklar.toml"
GITHUB_REPO = re.compile(r"https://github\.com/((?!.*\.\.)[\w.-]+/[\w.-]+?)(?:\.git)?/?")
DEPO_ADI = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")  # `..` ve tek `.` kesimi yok
GITHUB_HOSTLARI = frozenset({"github.com", "www.github.com"})


def yukle() -> dict:
    """Kaynak kaydı: `KESIF_KAYIT` (projenin kendi kaydı; Lonca'da `omurga/kaynaklar.toml`) ya
    da paketle gelen `kaynaklar.toml` (yalnız Keşifçi'nin taradığı kaynaklar)."""
    return toml_oku(os.environ.get("KESIF_KAYIT") or YOL)


def anahtar(url: str) -> str:
    """Eşleme ve yineleme anahtarı: GitHub reposu için `sahip/ad` (küçük harf, `.git` ve son `/`
    yok), öteki için url."""
    repo = repo_adi(url)
    return repo.lower() if repo else url.lower().rstrip("/")


def repo_adi(url: str) -> str | None:
    """GitHub repo adresinden `sahip/ad` adını verir; GitHub değilse None."""
    m = GITHUB_REPO.fullmatch(url)
    return m.group(1) if m else None


def github_deposu(adres: object) -> str | None:
    """Adresteki GitHub deposu `sahip/ad` (harfler korunur) ya da None. Host `urllib.parse` ile
    denetlenir: yalnız github.com (www.); `notgithub.com/…` ya da başka hostun yolundaki
    `github.com/…` değil. https, git+https, git://, ssh://, `git@github.com:sahip/ad` ve şemasız
    `github.com/sahip/ad`; `.git` eki düşer, `..` taşıyan ad reddedilir."""
    if not isinstance(adres, str):
        return None
    metin = adres.strip()
    if metin.startswith("git@github.com:"):
        metin = "ssh://git@github.com/" + metin.removeprefix("git@github.com:")
    elif "://" not in metin:
        metin = f"https://{metin}"
    try:
        parca = urllib.parse.urlsplit(metin)
        host = parca.hostname
    except ValueError:
        return None
    sahip, _, kalan = parca.path.lstrip("/").partition("/")
    ad = f"{sahip}/{kalan.split('/')[0].removesuffix('.git')}"
    return ad if host in GITHUB_HOSTLARI and DEPO_ADI.fullmatch(ad) else None


def kayit_durumu(veri: dict) -> dict[str, str]:
    """{anahtar: "kayıtta: <durum>" | "elendi: <neden>"} (GitHub reposu ve öteki adresler);
    once-var-mi adayları buna göre işaretler."""
    durum = {anahtar(k["url"]): f"kayıtta: {k['durum']}" for k in veri.get("kaynak", [])}
    durum |= {
        anahtar(e["url"]): f"elendi: {e['neden']}" for e in veri.get("elenen", []) if e["url"]
    }
    durum |= {e["ad"].lower(): f"elendi: {e['neden']}" for e in veri.get("elenen", [])}
    return durum
