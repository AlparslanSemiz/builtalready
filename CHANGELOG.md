# Değişiklikler

Biçim: [Keep a Changelog](https://keepachangelog.com/tr/1.1.0/); sürümler [SemVer](https://semver.org/).
`--json` sözleşmesindeki kırıcı değişiklik ana sürümü artırır (`docs/json-sozlesmesi.md`).

## [Yayımlanmadı]
- "Kaç listede" sayısı yerel dizinden: art arda sorgular 12-45 sn yerine 7-11 sn.
- Hakem: README'si kısa araca liste açıklaması ve ana sayfa kanıtı; "kullan" için tam README denetimi;
  hükümde risk notu (`ayrinti.risk`); bağlam artık şart sayılmıyor.
- `SKILL.md`: yeni projede işi parçalara ayırıp hazırlarını birleştirme akışı; kurmadan çalıştırma (`uvx`).

## [0.1.0] - 2026-12-16 (alpha)
### Eklendi
- Lonca'dan geçmişiyle taşındı (`omurga once-var-mi` → `kesifci`); davranış aynı: aynı donmuş
  önbellekle `--json` çıktısı 12 sorguda bayt bayt aynı.
- `kesifci kur` (veri dosyalarını sırayla kurar/günceller), `kesifci durum` (veri, yaş, boyut,
  CLI erişimi), `kesifci sinav <dosya>`, `kesifci ara "<sorgu>"`.
- `kesifci yenilik`: haftalık yeni araç taraması.
- `SKILL.md` (ajan kılavuzu), `docs/json-sozlesmesi.md`, CI (lint, biçim, tip, sınır, test; ağsız).
### Değişti
- Ortam değişkenleri `LONCA_*` → `KESIF_*`; veri kökü `~/.cache/kesifci/` (eski yerler okunur).
- Kaynak listesi pakette; proje kaydı `KESIF_KAYIT` ile.
