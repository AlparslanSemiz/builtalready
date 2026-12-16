# Yapılacaklar

Sıra budur; biten işaretlenir. Geçmiş: Lonca `kayit/2026-12-15-kesif-2.md`, kararlar `KARARLAR.md`,
testlerden çıkan bulgular `kayit/bulgular.md`.

## Alpha'dan beta'ya
- [ ] Kilitli testin kalanı: L3 (az bilinen 40 araç, ilk 10'da ≥ 24), L1b (yeni 20 şartlı ihtiyaç), L4 (hızlı, 45 araç); sınırlar ve sonuçlar `kayit/kilitli-test.md`
- [ ] L1b geçerse hakem `--derin` ile kendiliğinden açılır (`amac.DERINDE`, KS-7), yeni sürüm
- [ ] Her projede kendiliğinden: komut ve ajan kılavuzu (`SKILL.md`) Mac'te ve kasa'da kurulu
- [ ] Bir hafta gerçek kullanım, en az iki projede: kaç kez soruldu, kaç kez hazır araç kullanıldı, kaç kez yanlış yönlendirdi
- [ ] Codex incelemesi (kullanım sınırı yüzünden 10. turdan beri yalnız Claude denetledi) ve Gemini önerisi

## Aramanın eksikleri
- [x] README'si kısa araçta ek kanıt: ana sayfa ve liste açıklaması (B4)
- [x] Sonuçta risk notu: lisanssız, birkaç günlük depo (B6)
- [x] README'nin tamamı okunmadan "kullan" denmesin (B3)
- [x] Amaç belirtimi bağlamı şart saymasın (B5)
- [ ] B3, B4, B5'in isabete etkisi: yanmış L1 ve L2 setlerinde yeniden ölçüm (model sınırı açılınca)
- [ ] İki model de doluyken Türkçe sorgu (B7): Gemini CLI üçüncü aile ya da yerel çeviri
- [ ] Stack Exchange'in kalan ≈ 13.300 sorusu (`kesifci kaynak-kur --hub softwarerecs.stackexchange.com`, günde 280 istek), sonra katkısı ölçülür
- [ ] Show HN dizini: Hacker News'ten seçilmemiş sorularla yeniden ölçülür
- [ ] Model CLI'ı kasa'nın WSL'inde erişilir olsun

## Düzenli işler
- [ ] Haftalık `kesifci yenilik`, taze katalog ve dizin güncellemesinin zamanlaması
- [ ] Haftada 10 yeni soru; `[[yazilan]]` kanıt kapısı
- [ ] Temizlik: `~/.cache/lonca/deney-*` (ölçümler bitince)
