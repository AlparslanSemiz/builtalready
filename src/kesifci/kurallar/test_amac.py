"""Amaç belirtimi (saf): çağıranın amacı "girdi", birleşimde çağıran ezer, koşullar kesilmez ve
belirtim yokken cümle koşul yapılmaz, varsayım satırı yalnız modelin varsaydıkları."""

from omurga.kesif.kurallar import amac as kam

MODEL = {
    "is": "Lint markdown files.",
    "bicim": {"deger": "cli", "kaynak": "varsayim"},
    "dil": {"deger": "", "kaynak": "varsayim"},
    "ortam": {"deger": "Linux", "kaynak": "girdi"},
    "must": [{"metin": "lint markdown", "kaynak": "girdi"},
             {"metin": "fix automatically", "kaynak": "varsayim"}],
    "must_not": [{"metin": "Node.js", "kaynak": "girdi"}],
    "anchors": ["DavidAnson/markdownlint"],
    "queries": ["markdown linter"],
    "names": ["igorshubovych/markdownlint-cli"],
}  # fmt: skip


def test_girdi_her_kosulu_girdi_eksik_alan_bos():
    g = kam.girdiden({"is": "x", "must": ["a", {"metin": "b", "kaynak": "varsayim"}],
                      "bicim": "kutuphane"})  # fmt: skip
    assert g["must"] == [{"metin": "a", "kaynak": "girdi"}, {"metin": "b", "kaynak": "girdi"}]
    assert g["bicim"] == {"deger": "kutuphane", "kaynak": "girdi"} and g["must_not"] == []
    assert g["dil"] == {"deger": "", "kaynak": "varsayim"} and not kam.verildi_mi(g, "dil")


def test_birlesimde_cagiran_ezer_listede_once_cagiran_tekrar_yok():
    g = kam.girdiden({"is": "Check docs.", "must_not": ["node.js", "Docker"], "bicim": "eylem"})
    b = kam.birlestir(MODEL, g)
    assert b["is"] == "Check docs." and b["bicim"] == {"deger": "eylem", "kaynak": "girdi"}
    assert [k["metin"] for k in b["must_not"]] == ["node.js", "Docker"]  # Node.js tekrarı düştü
    assert b["ortam"] == MODEL["ortam"] and b["queries"] == MODEL["queries"]
    assert kam.birlestir(None, g)["must_not"] == g["must_not"]
    eski = kam.birlestir({"queries": ["q"], "names": ["n"]}, None)  # eski şemadaki öneri
    assert eski["queries"] == ["q"] and eski["must"] == [] and kam.kosullar(eski) == []


def test_kosullar_kaynakli_bicim_dil_ortam_kesilmez():
    k = kam.kosullar(MODEL)
    assert [(x["tur"], x["kaynak"]) for x in k] == [
        ("must", "girdi"), ("must", "varsayim"), ("must", "varsayim"), ("must", "girdi"),
        ("must_not", "girdi")]  # fmt: skip
    assert k[2]["metin"] == kam.BICIM_METNI["cli"] and k[3]["metin"] == "runs on Linux"
    cok = dict(MODEL, must_not=[{"metin": f"x{i}", "kaynak": "girdi"} for i in range(6)])
    assert sum(x["tur"] == "must_not" for x in kam.kosullar(cok)) == 6  # 3'e kesilmez
    bicimsiz = dict(MODEL, bicim={"deger": "fark_etmez", "kaynak": "girdi"})
    assert kam.BICIM_METNI["cli"] not in str(kam.kosullar(bicimsiz))


def test_varsayim_yalniz_modelin_varsaydigi_satir_tek():
    v = kam.varsayimlar(MODEL)
    assert v == [{"alan": "is", "metin": "Lint markdown files."},
                 {"alan": "bicim", "metin": "cli"},
                 {"alan": "must", "metin": "fix automatically"}]  # fmt: skip
    assert kam.varsayimlar(MODEL, is_girdi=True)[0]["alan"] == "bicim"
    assert kam.varsayim_satiri(v).startswith("Varsayım: iş: Lint") and "\n" not in str(v)
    assert kam.varsayim_satiri([]) == ""


def test_dil_ortam_varsayimi_varsayim_kalir_elemez():
    from omurga.kesif.kurallar import hakem as kh

    m = dict(MODEL, dil={"deger": "Rust", "kaynak": "varsayim"})
    k = kam.kosullar(m)
    dil = next(x for x in k if x.get("alan") == "dil")
    assert dil["kaynak"] == "varsayim" and next(x for x in k if "Linux" in x["metin"])[
        "kaynak"
    ] == ("girdi")
    durum = dict.fromkeys(range(1, len(k) + 1), "unknown") | {k.index(dil) + 1: "violated"}
    assert kh.etiket(k, durum)[0] == "varsayim_ihlal"  # varsayılan dil çiğnense de elenmez


def test_fark_etmez_varsayimi_varsayim_satirina_girmez():
    m = dict(MODEL, bicim={"deger": "fark_etmez", "kaynak": "varsayim"})
    assert not any(v["alan"] == "bicim" for v in kam.varsayimlar(m))


def test_sigdir_cagiraninki_basta_modelinki_girdi_isaretli_olsa_da_kesilir():
    model = dict(MODEL, must=[{"metin": f"m{i}", "kaynak": "girdi"} for i in range(3)])
    girdi = kam.girdiden({"must": ["g"]})
    a, dusen = kam.sigdir(kam.birlestir(model, girdi), {"must": 2})
    assert [k["metin"] for k in a["must"]] == ["g", "m0"] and dusen == 2


def test_istenmeyen_dil_ayni_anda_istenen_dil_kosulu_olmaz():
    """Gerçek koşu (16.12): "Python tip denetleyicisi, Python'la yazılmamış" hem "written in
    Python" zorunlusu hem istenmeyeni oldu."""
    dil = {"deger": "Python", "kaynak": "girdi"}
    haric = [{"metin": "written in Python", "kaynak": "girdi"}]
    a = kam.birlestir({"is": "type checker", "dil": dil, "must_not": haric}, None)
    assert [(k["tur"], k["metin"]) for k in kam.kosullar(a)] == [("must_not", "written in Python")]
    a = kam.birlestir({"is": "type checker", "dil": dil | {"deger": "Go"}, "must_not": haric}, None)
    assert ("must", "written in Go") in [(k["tur"], k["metin"]) for k in kam.kosullar(a)]
