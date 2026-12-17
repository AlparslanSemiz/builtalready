# Testlerden çıkan bulgular

Her set koşulup yandıktan sonra kaçan ve yanlış çıkan sorular tek tek incelenir; bulgu burada
nedeni, düzeltmesi ve kanıtıyla durur. "Kapandı" yalnız kodda düzeltme ve sınama varsa yazılır;
isabete etkisi bir sonraki ölçümde ayrıca yazılır.

| No | Nereden | Bulgu | Neden | Düzeltme | Durum |
|---|---|---|---|---|---|
| B1 | L1 | Tanınmış araçlar (umami, gitea, hugo) geriye düşüyor | Olumsuzluk komşu sözcüğe uygulanıyordu ("no cookies, self-hosted") | Olumsuzluk kendi cümleciğinde kalır (`kanit.Dizi`) | kapandı (Lonca PR #222); yanmış ilk 9 soruda ilk 3 7, ilk 10 9 |
| B2 | L1 | Açık kaynak ve konu şartları kanıtsız | README'de yazmıyor, GitHub alanında var | Lisans ve konulardan kanıt | kapandı (Lonca PR #222) |
| B3 | L2 (6. soru) | Yanlış "kullan" | "Kapsam dışı" notu README'nin sonunda | Sınırlama cümleleri ilk bakışa; ilk 3 "uygun" aday tam README ile yeniden sınanır, çelişki "doğrula"ya indirir (`CELISKI`) | kapandı; model ölçümü bekliyor |
| B4 | L1 | Doğru araç "kanıtlanmadı" kalıyor | README boş: doğru 148 aracın 13'ünde girişi 1.000 harften kısa (DokuWiki, Zotero, mdBook, Bugsink) | Liste açıklaması ve ana sayfa (`ek_kanit`); denenen 12 araçta 12 ek kanıt, 2,3 sn | kapandı; model ölçümü bekliyor |
| B5 | L1 (5, 7, 17, 18, 19. soru) | Bağlam şart sayılıyor ("küçük ekibe uygun", "CI ortamı") | Belirtim istemi ayırmıyordu | İstem: kim, nerede, neden şart değildir | kapandı; model ölçümü bekliyor |
| B6 | L2 denetimi | Öndeki adayın riski görünmüyor (lisanssız, iki günlük depo) | Hüküm yalnız şartlara bakıyordu | `hakem.ayrinti.risk` ve hüküm satırında "dikkat" | kapandı |
| B7 | Taşıma günü (gerçek kullanım) | İki modelin sınırı birden dolunca Türkçe sorgu ilgisiz aday veriyor; araç eksik diye uyarıyor (çıkış 3) | Modelsiz yol İngilizce sözlüğe dayanıyor | Kılavuz: ajan 2-5 sözcüklük İngilizceyle yeniden sorar (yanmış L1, modelsiz: cümle ilk 10 8, kısa 10). Modelsiz yol az bilinen araçta zayıf: açık 45 soruda ilk 10 7, modelle 15 (17.12). Üçüncü aile (Gemini CLI) kotası açılınca denenecek | kısmen |
| B8 | B7 ölçümü | Art arda sorulan hızlı sorgu 12-45 sn, bir toplu koşuda ortalama 78 sn | `awesome.ecosyste.ms` tek istekte 34 sn'ye çıkıyor; oradan yalnız "kaç listede" alınıyordu | Sayı yerel dizinden (`kaynak_yuva.liste_izi`); dizin yoksa site yedek. Sorgu 7-11 sn | kapandı; açık 45 soruda modelle ilk 3 18 → 18, ilk 10 23 → 22 (bir soru 7. sıradan 11.'ye) |
