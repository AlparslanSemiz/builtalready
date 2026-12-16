# Kilitli testler

Kural: her set bir kez koşulur; sınırlar sonuç görülmeden buraya yazılır ve sonra değişmez. Koşan
taraf soru metnini ve cevapları açmaz, yalnız toplamları okur. Koşulmuş set yanmıştır.

## 16.12.2026, birinci koşu (Lonca `main` 756d72d)
| No | Set | Sonuç | Sınır | Karar |
|---|---|---|---|---|
| L1 | 20 şartlı ihtiyaç, derin + hakem | ilk 10 18, ilk 3 13; ihlal ilk 3'te 1; yanlış "güçlü aday yok" 0 | 17 / 14 / ≤ 2 / ≤ 1 | KALDI |
| L2 | 30 "hazırı yok", derin + hakem | yanlış "kullan" 1 (beş "kullan"ın dördü doğru çıktı) | ≤ 2 | GEÇTİ |

L3 (az bilinen 40 araç) ve L4 (hızlı, 45 araç) sürüyor; sınırları Lonca `kayit/2026-12-15-kesif-2.md`'de.

## 16.12.2026, ikinci koşu: L1b (Lonca `main` 1f01c4c, `LONCA_HAKEMLI=1`)
Yazıldığı an: 22.45, set hiç koşulmadan. Set: `kilitli-kosul-2`, 20 şartlı ihtiyaç; kabul listesi bu
kez geniş (soru başına ortalama 5 araç), yazarı aracı görmedi.

| Ölçü | Sınır |
|---|---|
| kabul edilen araç ilk 10'da | ≥ 18 |
| kabul edilen araç ilk 3'te | ≥ 16 |
| şartı çiğneyen araç ilk 3'te | ≤ 2 |
| yanlış "güçlü aday yok" | ≤ 1 |

Dördü birden tutarsa hakem `--derin` ile kendiliğinden açılır; biri kaçarsa deneysel kalır.
