# kesifci (alpha, arşiv)

> Geliştirme İngilizce `toolscout` reposunda sürüyor; burası geçmişiyle birlikte saklanır.

Yazmadan önce hazır araç arar: "bunu biri yapmış mı?" sorusuna aday listesi ve kanıt verir.
Lonca'nın `omurga once-var-mi` komutu olarak doğdu (14-16.12.2026), geçmişiyle buraya taşındı.

## Ne yapar
- İhtiyacı (kısa sorgu ya da cümle) GitHub aramasında, paket dizinlerinde (npm, crates.io,
  Homebrew), Hacker News'te, yerel katalogda (≈ 430 MB GitHub dökümü), awesome listelerinde ve kaynak
  dizininde arar; adayları içerik, kullanım, bakım ve lisansla sıralar (yıldız tek başına değil).
- İki ve daha çok sözcükte abonelikteki resmî model CLI'larına (Codex, düşerse Claude) tek soru
  sorar; model aday uyduramaz, her ad katalogda ya da GitHub'da doğrulanır.
- `--derin`: iki aile web'de aynı anda arar, hakem README alıntılarıyla hüküm verir (kullan,
  doğrula, parçasını al, güçlü aday yok); şartı çiğneyen aday elenir.
- Eksik sonucu tam gibi sunmaz: taranamayan kaynak tablonun başında yazar, çıkış kodu 3 olur.
- Ücretli API, anahtar isteyen model ve kazıma yasaklı site kullanmaz; her parça bu makinede koşar.

## Kurulum
```
uv tool install git+https://github.com/AlparslanSemiz/kesifci@v0.1.0   # kalıcı komut
uvx --from git+https://github.com/AlparslanSemiz/kesifci@v0.1.0 kesifci "…"  # kurmadan
kesifci kur      # veri dosyaları: katalog (duckdb ister: `kesifci[kur]`, ≈ 30 dk), taze katalog,
                 # kaynak dizini, ihtiyaç metni; `--gomme` derin kipin gömmesi (`kesifci[gomme]`)
kesifci durum    # hangi veri var, nerede, yaşı, boyutu; codex/claude/gh erişimi
```
Veri yoksa araç onsuz koşar (yalnız ağ kaynakları). Yeri `$XDG_CACHE_HOME`/`~/.cache` altında
`kesifci/`; Lonca döneminin dosyaları (`~/.cache/lonca/katalog`, `~/.cache/lonca/kaynak-dizini`,
`~/.cache/lonca-kesifci`) varsa kopyalanmadan kullanılır, taşımak sizin kararınız.
GitHub için `gh auth login` önerilir (anonim kota saatte 60 istek).

## İki kullanım
- **Hızlı (≤ 60 sn; her yeni dosyadan önce):** `kesifci "markdown link checker"`; ajan için
  `kesifci "…" --json` (sözleşme `docs/json-sozlesmesi.md`), modelsiz `--modelsiz`.
- **Derin (birkaç dakika; üstüne altyapı kurulacak seçimde):** `kesifci --derin "…"` ya da amaçla
  `kesifci --amac "…" --kisit "…" --haric "…"`. Ajanlar için kısa kılavuz: `SKILL.md`.
- **Haftalık:** `kesifci yenilik` (Hacker News, GitHub Trending, Console.dev, selfh.st, This Week in
  Rust): yeni araçlar ve "bunu biz yazmıştık, hazırı çıkmış olabilir" eşleşmeleri.
- Sınav: `kesifci sinav <dosya>` (kısa ve cümle sorgusu, model kapalı ve açık; geçmişle fark).

Çıkış kodları: 0 tam, 1 hiçbir kaynak taranamadı, 2 komut satırı hatası, 3 sonuç eksik, 130/143 kesildi.
Ayarlar ortam değişkenidir (`KESIF_` öneki): `KESIF_KAYIT` (projenin kendi kaynak kaydı; kayıt
eşleşmesi, `--kol`, `--yazilan`), `KESIF_MODELSIZ`, `KESIF_KATALOG` …

## Sınırlar
- Arama yokluğu kanıtlayamaz: "hiç yok" hükmü yok, en çok "güçlü aday yok".
- Modelsiz Türkçe sorgu zayıf (sözlük İngilizce); Türkçe için model yolu gerekir.
- GitHub kotası (arama 30/dk, saatte 5.000) dolarsa sonuç eksik işaretlenir.
- Katalog 2026-10-22'de dondu (OSSInsight kapandı); yeni depolar taze katalogdan gelir.
- Hakem (hüküm) deneysel: `KESIF_HAKEMLI=1` açar; yeni kilitli set geçince `--derin` ile
  kendiliğinden açılacak.
- Claude'un web araması yalnız dış yalıtımla açılır (Mac'te Seatbelt); yalıtım yoksa çağrılmaz.

## Ölçüm (16.12.2026; ayrıntı ve sınırlar Lonca `kayit/2026-12-15-kesif-2.md`)
| Ne | Sonuç |
|---|---|
| Hızlı, cümle (45 araç, doğrulama) | ilk 3'te 26, ilk 10'da 30; ≈ 10-30 sn |
| Hızlı, 2-5 sözcük (aynı 45) | ilk 3'te 18, ilk 10'da 22 |
| Web araması, az bilinen 40 araç | Claude 30, Codex 25, ikisinden biri 33; yalnız model ezberi 11 |
| Derin + hakem, kilitli 20 şartlı ihtiyaç | ilk 10'da 18, ilk 3'te 13 (sınır 14: kaldı); bağımsız denetimde öndeki araç 19'unda bütün şartları karşılıyor |
| Derin + hakem, kilitli 30 "hazırı yok" | yanlış "kullan" 1 (sınır 2: geçti) |

Her zaman bulmaz: yepyeni araçların bir kısmı, hiçbir yerde anlatılmamış araçlar ve iki modelin
kullanım sınırının birden dolduğu an. O zaman "yok" demez, eksik olduğunu söyler.

## Üçüncü taraf veri
Katalog: OSSInsight (PingCAP) GitHub dökümü, ODC-BY (atıf zorunlu). Taze katalog: ClickHouse play
`github_repos_history` (GitHub üst verisi; lisans belirsiz, demo hizmeti). Tarif ve dizin: awesome
listeleri (lisans liste başına, `src/kesifci/hublar.toml`), awesome.ecosyste.ms ve Stack Exchange
(CC BY-SA 4.0), tldr-pages (CC BY 4.0), Debian paket açıklamaları (paket lisansları). Atıflar
çıktının altında da yazılır.

## Lisans
Özel repo; lisans şimdilik yok (sahibin kararı). Herkese açılırsa önce lisans seçilir ve
`KARARLAR.md`'deki temizlik listesi uygulanır.

## Geliştirme
`uv run pytest`, `uv run ruff check .`, `uv run basedpyright`, `uv run lint-imports` (CI aynısını
koşar). Dış parçalar (`src/kesifci/dis/`) yalnız `_dis.py` kapısından görülür.
