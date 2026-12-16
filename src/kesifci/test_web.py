"""Web aramalı aday üreticisi (gerçek CLI ve ağ yok; sahteler): Claude yalnız web araçlarıyla,
Codex `--search` ve salt okur koşar; cevap önbellekten ikinci kez sorulmaz, şema dışı cevap
reddedilir; doğrulamada 404 uydurma düşer, arşiv işaretlenir, paket deposuna çözülür; derin kip
yeni aday çıkmayınca ve çağrı tavanında durur, süre dolunca eksik der; kapalıyken ürün değişmez."""

import json

import pytest

from omurga.kesif import _dis, web, web_dogrula
from omurga.kesif import once_var_mi as ovm
from omurga.kesif._dis import Taranamadi, ag, claude_cli, codex_cli

ADAY = {"name": "o/a", "registry": "github", "seen_at": ["https://news.ycombinator.com/x"],
        "why": "iyi"}  # fmt: skip


def _repo(ad, **ek):
    return json.dumps({"full_name": ad, "html_url": f"https://github.com/{ad}",
                       "stargazers_count": 5, **ek})  # fmt: skip


@pytest.fixture
def web_agi(monkeypatch, tmp_path):
    """Sahte GitHub (`o/a`, arşivli `o/b`, `p/q`) ve ecosyste.ms (`pypi q` → `p/q`; `npm
    disarida`, `kotu-kayit` deposuz; `kota` → 429; öteki 404); model önbelleği geçici dizinde."""
    monkeypatch.setenv("LONCA_WEB_ONBELLEK", str(tmp_path))
    depolar = {"o/a": _repo("o/a"), "o/b": _repo("o/b", archived=True), "p/q": _repo("p/q")}

    def gh(yol, *_, **__):
        if (ad := yol.removeprefix("repos/")) in depolar:
            return depolar[ad]
        raise Taranamadi("gh: Not Found", None, ag.Http(404))

    def https(adres):
        if adres.endswith("/pypi.org/packages/q"):
            return '{"repository_url": "https://github.com/p/q"}'
        if adres.endswith("/npmjs.org/packages/disarida"):  # deposu GitHub'da değil
            return ('{"repository_url": "https://git.example/x", '
                    '"registry_url": "https://www.npmjs.com/package/disarida"}')  # fmt: skip
        if adres.endswith("/npmjs.org/packages/kotu-kayit"):  # kayıt bağlantısı https değil
            return '{"registry_url": "javascript:alert(1)"}'
        raise Taranamadi("HTTP", None, ag.Http(429 if "kota" in adres else 404))

    monkeypatch.setattr(ovm.kk, "gh_oku", gh)
    monkeypatch.setattr(ovm.kk, "https_oku", https)
    return tmp_path


def test_claude_yalniz_web_araclariyla_codex_search_ve_salt_okur(monkeypatch):
    komutlar = []
    cikti = {"type": "result", "structured_output": {"candidates": []}, "usage": {}}

    def claude_kos(komut, _ortam):
        komutlar.append(komut)
        return 0, json.dumps(cikti), ""

    monkeypatch.setattr(claude_cli, "kos", claude_kos)
    monkeypatch.setattr(_dis.bilesim, "sarici_sec", lambda *_, **__: None)  # yalıtım yok
    with pytest.raises(web.WebYok, match="yalıtım kapalı"):  # bileşim koruyucusu: model çağrılmaz
        web._claude("ihtiyaç", 5)
    assert komutlar == []
    secilen = []
    monkeypatch.setattr(_dis.bilesim, "sarici_sec", lambda *_, web: secilen.append(web) or (
        lambda komut, _dizin: komut))  # fmt: skip
    assert web._claude("ihtiyaç", 5) == {"candidates": []}
    tools = komutlar[0][komutlar[0].index("--tools") + 1]
    ayar = json.loads(komutlar[0][komutlar[0].index("--settings") + 1])["permissions"]
    assert tools == "WebSearch,WebFetch" and ayar["allow"] == ["WebSearch", "WebFetch"]
    assert secilen == [True]  # web koşusu kendi yalıtımını seçer (Mac'te Seatbelt)
    assert "Read(~/.ssh/**)" in ayar["deny"]  # bileşimin sır yolu yasakları korunur
    assert "--permission-mode" in komutlar[0]
    arac = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}
    monkeypatch.setattr(claude_cli, "kos", lambda *_: (0, f"{json.dumps(arac)}\n"
                                                         f"{json.dumps(cikti)}", ""))  # fmt: skip
    with pytest.raises(web.WebYok, match="web dışı araç"):
        web._claude("ihtiyaç", 5)

    def codex_kos(komut, _ortam):
        komutlar.append(komut)
        return 1, "", "kota"

    monkeypatch.setattr(codex_cli, "kos", codex_kos)
    with pytest.raises(web.WebYok, match="codex 1"):
        web._codex("ihtiyaç", 5)
    k = komutlar[-1]
    assert k[:3] == ["codex", "--search", "exec"]
    monkeypatch.setattr(_dis.bilesim, "codex_sarmalayici", lambda _ayar: "/sarmalayici")
    with pytest.raises(web.WebYok, match="sarmalayıcı --search"):
        web._codex("ihtiyaç", 5)
    assert k[k.index("-s") + 1] == "read-only"
    assert "features.shell_tool=false" in k


def test_onbellek_ikinci_kez_sormaz_sema_disi_reddedilir(monkeypatch, web_agi):
    cevaplar = iter([{"candidates": "bozuk"}, {"candidates": [ADAY]}])  # üçüncüsü yok
    monkeypatch.setitem(web.SORUCULAR, "claude", lambda *_: next(cevaplar))
    with pytest.raises(web.WebYok, match="şemaya"):  # şema dışı cevap önbelleğe girmez
        web.sor("claude", "x", 5)
    assert web.sor("claude", "x", 5)[1]["onbellek"] is False
    veri, bilgi = web.sor("claude", "x", 5)  # modele gitseydi StopIteration
    assert (veri, bilgi["onbellek"]) == ({"candidates": [ADAY]}, True)
    assert len(list(web_agi.glob("claude/*.json"))) == 1


@pytest.mark.usefixtures("web_agi")
def test_dogrulama_uydurma_dusurur_arsiv_isaretler_paket_cozer():
    adaylar = [{"ad": ad, "kayit": kayit, "urller": ["https://a.example"], "gerekce": ""}
               for ad, kayit in (("o/a", "github"), ("o/b", "github"), ("yok/yok", "github"),
                                 ("q", "pypi"), ("nope", "npm"), ("kota", "npm"))]  # fmt: skip
    dogru, sayac = web_dogrula.dogrula(adaylar)
    assert [a["ad"] for a in dogru] == ["o/a", "o/b", "p/q"]
    assert dogru[1]["bayrak"] == ["arşivli"]
    assert sayac == {"uydurma": 1, "paket_yok": 1, "okunamadi": 1, "fazla": 0}


@pytest.mark.usefixtures("web_agi")
def test_derin_tek_cagri_oto_once_codex_duserse_bir_kez_claude(monkeypatch):
    sorulan = []

    def sahte(aile, cevap):
        def sor(istem, _sure):
            sorulan.append(aile)
            if cevap is None:
                raise web.WebYok("kullanım sınırı")
            return {"candidates": cevap}

        return sor

    monkeypatch.setitem(web.SORUCULAR, "codex", sahte("codex", None))
    monkeypatch.setitem(web.SORUCULAR, "claude", sahte("claude", [ADAY, ADAY | {"name": "o/b"}]))
    sonuc = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    web.ekle(sonuc, "ihtiyaç", "oto")  # `--derin`: anahtarsız oto, tek çağrı
    assert sorulan == ["codex", "claude"] and sonuc["web"]["aile"] == "claude"
    assert "claude, tek çağrı; düşen: codex: kullanım sınırı" in sonuc["web"]["not"]
    assert ovm.kt.json_izdusumu(sonuc | {"aranan": "x"})["web"]["aile"] == "claude"
    monkeypatch.setitem(web.SORUCULAR, "claude", sahte("claude", None))
    bos = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    web.ekle(bos, "başka", "oto")
    assert (
        bos["web"]["aile"] is None and bos["web"]["eksik"] and "codex" in bos["taranamadi"]["web"]
    )
    assert any("web araması eksik" in n for n in ovm.kt.eksik_nedenleri(bos))


def test_aile_secimi_anahtar_once_derin_oto(monkeypatch):
    assert web.aileler() == () and web.aileler("oto") == ("codex", "claude")
    monkeypatch.setenv(web.ANAHTAR, "claude")
    assert web.aileler("oto") == ("claude",)
    monkeypatch.setenv(web.ANAHTAR, "baska")
    assert web.aileler() == ()


def test_istem_amacla_is_kosul_bicim_haric_yalniz_eleme_kosulu():
    assert web.istem("cümle") == web.ISTEM.format(ihtiyac="cümle")  # belirtimsiz: ölçülen istem
    amac = {"is": "Lint markdown files.", "must": [{"metin": "checks links"}],
            "must_not": [{"metin": "Electron"}], "bicim": {"deger": "cli"}}  # fmt: skip
    metin = web.istem("cümle", amac)
    ihtiyac = metin.split("Need: ", 1)[1]
    assert ihtiyac.startswith("Lint markdown files.\nMust have: checks links\nForm: it is a com")
    assert metin.count("Electron") == 1 and "never search for these terms): Electron" in metin
    assert "cümle" not in metin


def test_derin_secenegi_iki_aileyi_ister(monkeypatch):
    alinan = []
    monkeypatch.setattr(ovm, "tara", lambda s, kol=None, **ek: alinan.append(ek) or {
        "adaylar": [], "bakilan_kaynaklar": ["x"], "taranamadi": {}, "model": ""})  # fmt: skip
    monkeypatch.setattr(ovm, "tablo", lambda *_: "")
    monkeypatch.setattr(ovm.kt, "eksik_nedenleri", lambda _s: [])
    ovm.main(["markdown link checker", "--derin"])
    ovm.main(["markdown link checker"])
    assert alinan[0]["model"].web == "ikisi" and alinan[0]["model"].derin
    assert "model" not in alinan[1]


@pytest.mark.usefixtures("web_agi")
def test_ekle_kapaliyken_degistirmez_aciksa_web_kaynagiyla_kaynastirir(monkeypatch):
    sonuc = {"adaylar": [{"ad": "x/y", "kaynak": ["github-arama"]}], "taranamadi": {},
             "bakilan_kaynaklar": ["github-arama"]}  # fmt: skip
    web.ekle(sonuc, "ihtiyaç")
    assert "web" not in sonuc and len(sonuc["adaylar"]) == 1  # kapalı: hiçbir şey değişmez
    monkeypatch.setenv("LONCA_WEB", "claude")
    monkeypatch.setitem(web.SORUCULAR, "claude", lambda *_: {"candidates": [ADAY]})
    web.ekle(sonuc, "ihtiyaç")
    assert [a["ad"] for a in sonuc["adaylar"]] == ["x/y", "o/a"]
    assert sonuc["adaylar"][1]["kaynak"] == ["web"]
    assert sonuc["web"]["adaylar"][0]["urller"] == ["https://news.ycombinator.com/x"]
    monkeypatch.setitem(web.SORUCULAR, "claude", lambda *_: (_ for _ in ()).throw(web.WebYok("y")))
    web.ekle(sonuc | {"taranamadi": {}}, "başka")


@pytest.mark.usefixtures("web_agi")
def test_aday_baglantisi_yalniz_dogrulanmis_kayittan_modelin_adresinden_degil():
    """Güvenlik bulgusu (16.12): modelin "görüldüğü yer" adresi adayın birincil bağlantısı olmaz;
    depo bağlantısı `repos/` cevabından, deposuz paketinki kaydın kendi sayfasından (yoksa boş)."""
    saldirgan = "https://kotu.example/indir"
    adaylar = [{"ad": ad, "kayit": kayit, "urller": [saldirgan], "gerekce": ""}
               for ad, kayit in (("o/a", "github"), ("q", "pypi"), ("disarida", "npm"),
                                 ("kotu-kayit", "npm"))]  # fmt: skip
    dogru, _ = web_dogrula.dogrula(adaylar)
    linkler = [a["aday"]["link"] for a in dogru]
    assert linkler == ["https://github.com/o/a", "https://github.com/p/q",
                       "https://www.npmjs.com/package/disarida", ""]  # fmt: skip
    assert all(a["urller"] == [saldirgan] for a in dogru)  # yalnız ayrı "görüldüğü yer" alanında


def test_tara_web_ailesini_hakemden_once_iletir(bos_ag, monkeypatch):
    sira = []
    monkeypatch.setattr(ovm.web, "ekle", lambda s, q, istenen=None: sira.append(("web", istenen)))
    monkeypatch.setattr(ovm.hakem, "acik", lambda: True)
    monkeypatch.setattr(ovm.hakem, "degerlendir", lambda s, derin: sira.append(("hakem", None)))
    ovm.tara("disk usage", model=ovm.km.Hazir(None, None, False, "oto"))
    assert sira == [("web", "oto"), ("hakem", None)]


@pytest.mark.usefixtures("web_agi")
def test_ikisi_iki_aile_ayni_anda_birlesir_ikisinin_buldugu_one_biri_duserse_oteki(monkeypatch):
    b = ADAY | {"name": "o/b"}
    pq = {"name": "q", "registry": "pypi", "seen_at": ["https://pypi.org/q"], "why": ""}
    cevap = {"codex": [b, ADAY], "claude": [pq, ADAY | {"seen_at": ["https://reddit.com/r"]}]}
    monkeypatch.setitem(web.SORUCULAR, "codex", lambda *_: {"candidates": cevap["codex"]})
    monkeypatch.setitem(web.SORUCULAR, "claude", lambda *_: {"candidates": cevap["claude"]})
    sonuc = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    web.ekle(sonuc, "ihtiyaç", web.derin(True))
    assert [a["ad"] for a in sonuc["web"]["adaylar"]] == ["o/a", "o/b", "p/q"]  # ikisinde de: önde
    assert sonuc["web"]["adaylar"][0]["urller"] == [
        "https://news.ycombinator.com/x", "https://reddit.com/r"]  # fmt: skip
    assert (
        sonuc["web"]["aile"] == "claude+codex" and sonuc["web"]["not"] == "claude+codex, eşzamanlı"
    )
    assert sonuc["modeller"] == {"web": "claude+codex"}
    monkeypatch.setitem(web.SORUCULAR, "codex", lambda *_: (_ for _ in ()).throw(web.WebYok("x")))
    tek = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    web.ekle(tek, "başka", web.derin(True))
    assert (
        tek["web"]["aile"] == "claude" and tek["web"]["not"] == "claude, tek çağrı; düşen: codex: x"
    )
    assert tek["modeller"] == {"web": "claude", "dusen": {"web": "codex: x"}}
    monkeypatch.setitem(web.SORUCULAR, "claude", lambda *_: (_ for _ in ()).throw(web.WebYok("y")))
    bos = {"adaylar": [], "taranamadi": {}, "bakilan_kaynaklar": []}
    web.ekle(bos, "üçüncü", web.derin(True))
    assert bos["web"]["eksik"] and bos["taranamadi"]["web"] == "codex: x; claude: y"
