"""Keşif hattının saf kuralları (`omurga once-var-mi`): aday satırı, awesome satırı eşleme,
tekilleştirme ve altın sette isabet. G/Ç yok; ağ ve dosya `omurga/once_var_mi.py`'de."""

import re

LISTE_AZAMI = 6
GITHUB_LINKI = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
LISTE_SATIRI = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")
OLCULER = ("yildiz", "son_itme", "lisans", "acik_kayit", "sahip", "scorecard")  # bilinmezse "?"


def aday_repodan(r):
    """GitHub repo nesnesinden aday satırı; olmayan alan "?" kalır."""
    sahip = (r.get("owner") or {}).get("type")
    return {
        "ad": r["full_name"],
        "link": r.get("html_url") or f"https://github.com/{r['full_name']}",
        "yildiz": r.get("stargazers_count", "?"),
        "son_itme": (r.get("pushed_at") or "?")[:10],
        "lisans": ((r.get("license") or {}).get("spdx_id")) or "yok",
        "acik_kayit": r.get("open_issues_count", "?"),
        "sahip": {"Organization": "kurum", "User": "kişi"}.get(sahip or "", "?")
        + (" · arşiv" if r.get("archived") else ""),
        "scorecard": "?",
        "kaynak": [],
    }


def bos_aday(ad, link):
    """Ölçüleri bilinmeyen (`?`) boş bir aday satırı kurar."""
    return {"ad": ad, "link": link, **dict.fromkeys(OLCULER, "?"), "kaynak": []}


def aday_linkten(baslik, link):
    """Bağlantı GitHub reposuysa repo adayı, değilse başlıklı boş aday kurar."""
    m = GITHUB_LINKI.fullmatch(link)
    return bos_aday(m.group(1), f"https://github.com/{m.group(1)}") if m else bos_aday(baslik, link)


def kelimeler(sorgu):
    """Sorgunun üç harf ve üstü kelimeleri; yoksa sorgunun kendisi."""
    return [k for k in re.findall(r"\w+", sorgu.lower()) if len(k) >= 3] or [sorgu.lower().strip()]


def gecen(sozler, metin):
    """Metinde sözcük başında geçen sorgu sözcüğü sayısı (hooks'ta hook, qr-code'da code geçer)."""
    return sum(bool(re.search(rf"\b{re.escape(s)}", metin.lower())) for s in sozler)


def liste_ara(metin, sorgu):
    """Awesome README'sinde başlığında sorgu sözcüğü geçen satırlar; en çok sözcük eşleşen önce."""
    sozler, bulunan = kelimeler(sorgu), []
    esik = (len(sozler) + 1) // 2  # sözcüklerin en az yarısı başlıkta ya da açıklamada
    for satir in metin.splitlines():
        m = LISTE_SATIRI.match(satir)
        if not m or m.group(1).startswith("!"):
            continue
        baslik, link = m.group(1), m.group(2)
        basliktaki, toplam = gecen(sozler, baslik), gecen(sozler, f"{baslik} {m.group(3)}")
        if basliktaki and toplam >= esik:
            bulunan.append((basliktaki * 2 + toplam, baslik, link))
    bulunan.sort(key=lambda b: -b[0])
    return [aday_linkten(baslik, link) for _, baslik, link in bulunan[:LISTE_AZAMI]]


def ekle(adaylar, yeni, kaynak):
    """Aynı repo (harf duyarsız) tek satır; kaynaklar birleşir, bilinen değer "?"nin yerini alır."""
    for a in yeni:
        var = adaylar.setdefault(a["ad"].lower(), a)
        for alan, deger in a.items():
            if var.get(alan) == "?" and deger != "?":
                var[alan] = deger
        etiket = f"{kaynak} ({a['hn']})" if "hn" in a else kaynak
        if etiket not in var["kaynak"]:
            var["kaynak"].append(etiket)


def isabet(adaylar, kabul, ilk=10):
    """İlk `ilk` adayda kabul edilen ilk cevabın (sıra, aday) çifti; yoksa None."""
    kabuller = {k.lower() for k in kabul}
    for sira, a in enumerate(adaylar[:ilk], 1):
        if a["ad"].lower() in kabuller:
            return sira, a
    return None


def _kaynak_adi(etiket):
    return etiket.split(" (")[0]


def degerlendir(sorgu, sonuc):
    """Bir altın sorgunun tablo satırı: ilk 10 isabeti, bulan ve kaçıran kaynaklar (kabul edilen
    cevap o kaynağın adaylarında herhangi bir sırada var mı), taranamayanlar."""
    kabuller = {k.lower() for k in sorgu["kabul"]}
    bulan = {
        _kaynak_adi(e) for a in sonuc["adaylar"] if a["ad"].lower() in kabuller for e in a["kaynak"]
    }
    tutan = isabet(sonuc["adaylar"], sorgu["kabul"])
    kacan = [k for k in sonuc["bakilan_kaynaklar"] if k not in bulan]
    return [
        sorgu["metin"],
        f"✓ {tutan[0]}. {tutan[1]['ad']}" if tutan else "✗",
        ", ".join(sorted(bulan)) or "-",
        ", ".join(kacan) or "-",
        ", ".join(sonuc["taranamadi"]) or "-",
    ]


def olcum_raporu(sonuclar):
    """(altın sorgu, tara sonucu) çiftlerinden Markdown rapor ve geçer kararı: çekirdeğin hepsi
    ilk 10'da ise geçer; çekirdek dışı ayrı bölümdür, karara girmez."""
    metin, gecti = [], True
    for baslik, cekirdek in (("Çekirdek", True), ("Çekirdek dışı (karara girmez)", False)):
        grup = [degerlendir(s, r) for s, r in sonuclar if s["cekirdek"] is cekirdek]
        tutan = sum(g[1] != "✗" for g in grup)
        metin += [f"### {baslik}: {tutan}/{len(grup)}", "", BASLIK, "|---|---|---|---|---|"]
        metin += ["| " + " | ".join(h.replace("|", "\\|") for h in g) + " |" for g in grup]
        metin.append("")
        if cekirdek:
            gecti = bool(grup) and tutan == len(grup)
            kacan = [g[0] for g in grup if g[1] == "✗"]
            karar = "GEÇER" if gecti else "KALDI (kaçan: " + "; ".join(kacan) + ")"
            metin.insert(0, f"Karar: {karar}\n")
    return "\n".join(metin).rstrip(), gecti


BASLIK = "| sorgu | ilk 10 | bulan kaynak | kaçıran kaynak | taranamadı |"
