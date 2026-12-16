# Kararlar

Keşifçi'nin Lonca'daki kararlarının özeti (tam metin Lonca `docs/03-kararlar.md`) ve taşımada
verilenler. Yeni karar sona, numarayla (`KS-n`) eklenir; geçersizleşen satır silinmez, durumu değişir.

## Lonca'dan gelenler
| No | Karar | Durum |
|---|---|---|
| K-329 (14.12.2026) | Keşif hattı: "önce var mı" aracı ayrı izde çok kaynaklı olur. Geçer ölçütü çekirdek altın setinde 20/20 (yıldız kaynağı kapalı), her hafta 10 yeni soru ve kaçanın nedeni kayıtta. Ücretli API ya da katman, anahtar isteyen model API'si ve kazıma yasaklı site yok; her parça kendi makinede koşar. Sahibin GitHub yıldızları yalnız ek kaynak. | onaylandı |
| K-331 (15.12.2026) | Ölçülüp pozitif çıkan yollar kalıcı girer: cümlede abonelik CLI'ına tek çağrı (model aday uyduramaz, ad katalogda doğrulanır; görülmemiş sınavda 5 → 20/20), ihtiyaç metni kaynağı (awesome, tldr, Debian; 5 → 10). Gömme araması kısa sorguda ilk 3'ü düşürdüğü için ana yoldan söküldü (yalnız `--derin` havuzunda). Modelsiz kip kalır ve ayrı raporlanır. Bağımsız ölçümle pozitif çıkan deney olağan PR akışıyla girer. | onaylandı |
| K-332 (15.12.2026) | Tek paket, dış dünyaya tek kapı (`_dis.py`), sınır araçla (import-linter, grimp testi). Kalıcı sınav (`--sinav`): kısa ve cümle sorgusu, model kapalı ve açık ayrı; geçmiş depo dışında, önceki koşuyla fark. Ayrı repo tetikleri sonradan sahip kararıyla sadeleşti (16.12, I-405): açık işler bitince özel repoya. | onaylandı; ayrı repo bununla yapıldı |

(K-330 Lonca'nın belge tavanı kararıdır, Keşifçi'yle ilgisi yok.)

## Taşımada verilenler (16.12.2026)
| No | Karar | Gerekçe |
|---|---|---|
| KS-1 | Geçmiş `git filter-repo` ile korunur; yalnız Keşifçi dosyaları ve `git log --follow` ile bulunan eski adları, yeni yerlerinde. Taşıma `tasima/tasi.py` ile tekrar üretilebilir. | Kim, ne, neden izi kaybolmasın; elle taşıma tekrarlanamaz. |
| KS-2 | Omurga parçaları (ağ, süreç, model CLI koşucuları, yalıtım, şema, kaynak kaydı okuması) `kesifci/dis/` altında, yalnız gereken adlar budanarak (Lonca'ya özgü kart, brif, kapı, `[[yazilan]]` denetimi yok). Yalıtım ve "yalıtım yoksa web aracı yok" koruması aynen. | Paket tek başına kurulabilsin; Lonca'ya bağımlılık yok. |
| KS-3 | Ortam değişkenleri `LONCA_*` → `KESIF_*` (aynı uzunluk: satır ve modül tavanları değişmez). | `KESIFCI_` iki harf uzatıp 300 satırlık modülü tavanın üstüne taşıyordu. |
| KS-4 | Veri kökü `$XDG_CACHE_HOME`/`~/.cache` altında `kesifci/`; Lonca döneminin dosyaları yeni yerde dosya yoksa kopyalanmadan, açık yol ayarıyla kullanılır (`yollar.py`, `kesifci durum`). | Kullanıcının veri taşıma kararı kendisinin; 3 GB kopya yok. |
| KS-5 | Kaynak listesi paketle gelir (`kaynaklar.toml`: yalnız taranan kaynaklar); projenin kendi kaydı `KESIF_KAYIT` ile verilir (kayıt eşleşmesi, `--kol`, `--yazilan`). | Her projede kayıtsız çalışsın; Lonca'da çıktı bayt bayt aynı kalsın. |
| KS-6 | Lisans yok (özel repo); herkese açmak ayrı sahip kararı, önce aşağıdaki temizlik. | Sahibin kararı. |
| KS-7 | Hakem deneysel: `KESIF_HAKEMLI=1` ile açılır. Kabul listesi geniş yeni kilitli set (`kilitli-kosul-2`) önceden yazılan sınırları geçince `amac.DERINDE` True olur, `--derin` hüküm verir. | Kilitli L1 bir eksikle kaldı; sınır sonuç görüldükten sonra değiştirilmez. |

## Herkese açılırsa gereken temizlik (16.12.2026 sayımı; `tasima/` hariç)
- Commit yazarı: 328 commit'te ad ve GitHub noreply adresi (323'ü numaralı noreply); 61 ileti
  satırında GitHub kullanıcı adı (birleştirme iletileri). Gerekirse `git filter-repo --mailmap`.
- Bugünkü ağaç: GitHub kullanıcı adı 1 dosyada (README kurulum adresi); Lonca adı 18 dosyada 66
  geçiş; istek numarası (`I-nnn`) 29 dosyada 49; Lonca rol adları (Kethüda, müfettiş, kalfa, usta)
  9 dosyada 17; makine adları (ocak, kasa, bedesten) 9 dosyada 15; Lonca belge yolları (`kayit/`,
  `arastirma/`, `alanlar/`, `bilgi/`) 16 dosyada 20 (çoğu `kayit/yazilan.toml`'da).
- Geçmiş: sahibin adı 8 diff satırında (eski omurga docstring'leri); iletilerde I-numarası 46,
  Lonca 10 satır.
- `profiller.toml` ve `ayar.toml` Lonca'nın konuk yollarını taşır (`/etc/lonca`, `/opt/lonca-araclar`,
  `ocak` sarmalayıcısı); işlevsiz ama iç yapıyı anlatır.
- E-posta (gerçek adres), parola, belirteç: yok (gitleaks: geçmiş ve ağaç temiz).
