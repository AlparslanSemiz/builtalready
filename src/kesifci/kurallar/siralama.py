"""Keşif hattında sorgu genişletme ve sıralama (saf): terimler, GitHub arama varyantları, ilgi
(sorgu terimi ya da eş anlamlısı adayın adında, açıklamasında, konularında geçiyor mu) ve puan.
Puan yalnız yıldız değildir: ilgi, kaynakların kendi sıralaması (RRF), kaç kaynakta göründüğü,
kullanım (indirme, bağımlı, awesome), bakım tazeliği, lisans ve arşiv. Ağırlıklar altın sette
(`--olc`) ölçülerek seçildi; aşırı uydurmamak için az ve yuvarlak tutuldu."""

import itertools
import math
import re
from datetime import date

from omurga.kurallar.kesif import gecen


def terimler(sorgu, sozluk):
    """Aramaya girecek sözcükler ve dil süzgeci: dolgu ve -ly zarfı düşer, dil adı süzgece döner."""
    sozler, dil = [], None
    for s in re.findall(r"[\w-]+", sorgu.lower()):
        if s in sozluk["diller"] and dil is None:
            dil = sozluk["diller"][s]
        elif s not in sozluk["dolgu"] and not (s.endswith("ly") and len(s) > 4) and s not in sozler:
            sozler.append(s)
    return sozler, dil


def varyantlar(sorgu, sozluk, azami=6):
    """GitHub repo araması için en çok `azami` (sorgu, sıralama) varyantı, öncelik sırasıyla: tam
    terimler, eş anlamlısı, ikililer (üç terimde hepsi, fazlasında komşular), kısa sorguda konu
    (`topic:`, yıldıza göre). Her varyanta dil süzgeci eklenir; tekrarlar düşer."""
    sozler, dil = terimler(sorgu, sozluk)
    if not sozler:
        return []
    es = [sozluk["es_anlam"].get(s, [s])[0] for s in sozler]
    ikili = itertools.combinations(sozler, 2) if len(sozler) == 3 else itertools.pairwise(sozler)
    aday = [(" ".join(sozler), None), (" ".join(es), None)]
    if len(sozler) == 2:
        aday += [(f"topic:{'-'.join(sozler)}", "stars")]
        aday += [(f"topic:{s}", "stars") for s in sozler]
    aday += [(" ".join(i), None) for i in ikili]
    ek = f" language:{dil}" if dil else ""
    return list(dict.fromkeys((q + ek, sira) for q, sira in aday))[:azami]


def kumeler(sorgu, sozluk):
    """Her arama terimi için {terim, eş anlamlıları} kümesi (ilgi ölçüsü)."""
    sozler, _ = terimler(sorgu, sozluk)
    return [{s, *sozluk["es_anlam"].get(s, [])} for s in sozler]


def ilgi(aday, terim_kumeleri):
    """Terim kümelerinden kaçının adayın metninde (ad, açıklama, konu) geçtiği, 0-1."""
    if not terim_kumeleri:
        return 0.0
    metin = re.sub(r"[-_/]", " ", aday.get("metin") or aday["ad"])
    return sum(any(gecen([t], metin) for t in k) for k in terim_kumeleri) / len(terim_kumeleri)


def rrf(sira, k=10):
    """Karşılıklı sıra kaynaşması (reciprocal rank fusion) katkısı: kaynağın kendi sıralaması
    (GitHub en iyi eşleşme, npm/crates arama puanı) birden çok varyantta toplanır."""
    return 1 / (k + sira)


def _log(deger):
    return math.log10(1 + deger) if isinstance(deger, int) and deger > 0 else 0.0


def _tazelik(aday, bugun):
    tarihler = [aday.get(k) for k in ("son_surum", "son_itme")]
    gecerli = [t for t in tarihler if isinstance(t, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", t)]
    if not gecerli:
        return 0.0
    gun = (bugun - date.fromisoformat(max(gecerli))).days
    return 1.0 if gun <= 365 else (-1.0 if gun > 3 * 365 else 0.0)


def puan(aday, terim_kumeleri, bugun):
    """Sıralama puanı: ilgi ağır basar; kullanım (yıldız, indirme, bağımlı, awesome bölümü) ilgiyle
    ölçeklenir (ünlü ama ilgisiz aday öne geçmesin); kaynak sırası (RRF), kaynak çokluğu ve bakım
    ekler; arşiv ve bilinmeyen lisans düşürür."""
    kaynak = {e.split(" (")[0] for e in aday["kaynak"]}
    uyum = ilgi(aday, terim_kumeleri)
    kullanim = (
        0.6 * _log(aday["yildiz"])
        + 0.25 * (_log(aday.get("indirme_ay")) + _log(aday.get("bagimli")))
        + _log(aday.get("awesome"))
    )
    return (
        4 * uyum
        + uyum * kullanim
        + 1.5 * (len(kaynak) - 1)
        + 8 * aday.get("rrf", 0.0)
        + _tazelik(aday, bugun)
        - 2.0 * bool(aday.get("arsiv"))
        - 0.5 * (aday["lisans"] in ("yok", "NOASSERTION"))
    )


def sirala(adaylar, terim_kumeleri, bugun):
    """Puana göre azalan; eşitlikte yıldız."""

    def anahtar(a):
        yildiz = a["yildiz"] if isinstance(a["yildiz"], int) else -1
        return (-puan(a, terim_kumeleri, bugun), -yildiz)

    return sorted(adaylar, key=anahtar)


def hn_uygun(baslik, link, terim_kumeleri):
    """HN sonucu aday olur yalnız bağlantı GitHub deposuysa ve başlıkta bir sorgu terimi geçerse."""
    depo = re.fullmatch(r"https?://github\.com/[\w.-]+/[\w.-]+/?", link or "")
    return bool(depo) and any(gecen([t], baslik) for k in terim_kumeleri for t in k)
