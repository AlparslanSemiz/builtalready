# `kesifci --json` sözleşmesi (sürüm 1)

Tek sorguda tek nesne; `--yazilan <ad>` ile sorgu başına bir nesnelik dizi. Çıktı UTF-8, girintili;
her metin temizlenmiş (ham ESC ve biçim karakteri yok). Alan eklemek uyumludur; alan silmek, adını
ya da türünü değiştirmek sözleşme sürümünü artırır ve `CHANGELOG.md`'ye yazılır.

## Üst düzey alanlar
| alan | tür | anlam |
|---|---|---|
| `aranan` | dizgi | sorgu |
| `kayitta` | `[durum, ad, url, not]` dizisi | kaynak kaydında eşleşen kayıtlar (`kullaniliyor`, `elendi` …) |
| `bakilan_kaynaklar` | dizgi dizisi | taranan kaynaklar |
| `taranamadi` | {kaynak: neden} | taranamayan kaynak ya da istek |
| `bulunamayan` | dizgi dizisi | zenginleştirmede bulunamayan adaylar |
| `uygulanamaz` | {kaynak: neden} | sorguyu kabul etmeyen kaynak (ölçümü bozmaz) |
| `komsu` | dizi | komşu konu aramaları |
| `adaylar` | aday dizisi | sıralı adaylar (aşağıda) |
| `model` | dizgi | model yolu notu (boşsa kullanılmadı) |
| `dogrulanmadi` | `{ad, link}` dizisi | ek kanaldan gelip doğrulanamayanlar (yuvaya girmez) |
| `eksik` | mantıksal | sonuç eksik mi (çıkış kodu 3) |
| `eksik_nedenleri` | dizgi dizisi | eksikliğin nedenleri |
| `arama`, `web`, `amac`, `modeller` | nesne | yalnız ilgili kip açıkken; `modeller` adım başına cevap veren aile ve düşenler |
| `hakem` | nesne | derin kipte: `hukum` (`kullan`, `dogrula`, `parca`, `guclu-aday-yok`, `belirsiz`; hakem çalışmadıysa null), `neden`, `sayilar`, `kapsam`, `etiketler`, `notlar`, `ayrinti` (öndeki adayın `kanitli`, `bilinmiyor`, `cignenen`, `dogrula`, `haric_bilinmiyor`, `tam_readme`, `risk` alanları) |

## Aday alanları
`ad` (`sahip/ad` ya da paket adı), `link`, `aciklama`, `yildiz`, `son_itme`, `son_surum`, `lisans`,
`kullanim`, `acik_kayit`, `sahip` (`kurum`/`kişi`), `scorecard`, `kalite` (notlar), `kaynak` (bulan
kaynaklar), `bizde` (kayıttaki durum), `tarif` (ihtiyaç metni kaynakları), `dil`, `konular`, `arsiv`,
`awesome`, `indirme_ay`, `bagimli`, `listede`. Bilinmeyen değer `?` ya da alan yok; değer uydurulmaz.

## Çıkış kodu
0 tam · 1 hiçbir kaynak taranamadı · 2 komut satırı hatası ya da ölçülemedi · 3 sonuç eksik · 130 (Ctrl-C) ya da
143 (süre kutusu) kesildi: stdout'ta JSON yerine "KESİLDİ, sonuç yok" satırı olur.
