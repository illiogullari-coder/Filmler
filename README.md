# 90'lar Nostalji RSS

GitHub Pages üzerinde yayımlanacak tek çıktı `rss.xml` dosyasıdır.

- 12 saatte bir GitHub Actions ile yenilenir.
- Her videonun süresi en az 30 dakikadır; daha kısa içerikler atlanır.
- RSS en fazla 100 kayıt tutar. Yeni kayıtlar geldikçe en eski kayıtlar çıkarılır.
- Aynı YouTube video kimliği ikinci kez eklenmez.
- Filmler ayrıca normalize edilmiş başlığa göre tekilleştirilir.
- Dizilerde farklı bölüm/video kimlikleri ayrı kayıt olarak eklenebilir.
- RSS öğesinde en fazla 60 karakterlik başlık ve video iframe'i bulunur. YouTube açıklamasında özet varsa iframe'in altında gösterilir.
- Türkçe karakterler UTF-8 XML olarak korunur.
- YouTube Data API anahtarı gerekmez; yt-dlp araması kullanılır.

## Kurulum
1. Dosyaları GitHub deposunun köküne yükleyin.
2. Settings > Pages > Deploy from a branch > `main` > `/ (root)` seçin.
3. Actions sekmesinden `Update RSS` iş akışını bir kez elle çalıştırın.
4. RSS adresi `https://KULLANICI.github.io/DEPO-ADI/rss.xml` olur.

## Önemli sınırlar
YouTube arama sonuçları yayın hakkını, gerçek Türkçe dublajı, 1990–1999 yapım yılını veya HD görüntü kalitesini kesin olarak doğrulamaz. Arama terimleri bunları hedefler; RSS'e düşen videoları yayınlamadan önce hak ve içerik uygunluğunu kontrol edin. YouTube açıklamasında özet yoksa özet alanı eklenmez. YouTube tarafındaki arama/erişim değişiklikleri güncellemeyi etkileyebilir.
