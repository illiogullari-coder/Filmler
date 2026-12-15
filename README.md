# Nostalji Film ve Dizi RSS (YouTube Data API)

Tek bir `rss.xml` üretir. GitHub Actions 12 saatte bir çalışır.

## Kurulum
1. ZIP içeriğini GitHub deponuzun kök dizinine yükleyin.
2. Google Cloud Console'da bir proje oluşturun ve **YouTube Data API v3** etkinleştirin.
3. API anahtarı oluşturun. Anahtarı mümkünse HTTP/API kısıtlamalarıyla koruyun; YouTube Data API v3 kısıtlamasını seçin.
4. GitHub deposunda **Settings → Secrets and variables → Actions → New repository secret** yolunu açın.
5. Secret adı `YOUTUBE_API_KEY`, değeri Google Cloud'dan aldığınız API anahtarı olsun.
6. **Actions → Update RSS → Run workflow** ile ilk çalıştırmayı başlatın.
7. GitHub Pages'i `main` dalı ve `/ (root)` klasörü üzerinden yayımlayın.
8. RSS adresiniz: `https://KULLANICI.github.io/DEPO-ADI/rss.xml`

## Filtreler
- Film ve dizi videoları için minimum süre 90 dakikadır.
- YouTube aramasında HD ve uzun video filtresi kullanılır; ayrıntıda 90 dakika ve gömülebilir olma durumu tekrar kontrol edilir.
- En fazla 100 kayıt, en yeniden eskiye sıralanır.
- Aynı video kimliği tekrarlanmaz; filmlerde başlık tekrarları da ayıklanır.
- Dizi kayıtları farklı video kimlikleriyle ayrı ayrı kalabilir.
- RSS içeriğinde video iframe'i ve varsa açıklama metni bulunur.
- Başlık 60 karakteri aşmaz.
- Yalnızca `rss.xml` yayın çıktısı olarak değiştirilir.

## Önemli sınırlar
YouTube Data API üretim yılını veya ses dilini güvenilir biçimde bildirmez. Arama ifadeleri Türkçe dublajı hedefler; Türkçe dublajı kesin garanti etmez. `videoDefinition=high` HD araması yapar. API, 1990–2026 üretim yıllarını kesin bir yapım yılı filtresi olarak uygulayamaz; bulunan videoların yükleme tarihi RSS sıralaması için kullanılır. Video yükleyicisinin yayın hakkı ayrıca doğrulanmalıdır.

API kotası: Her `search.list` çağrısı 100 birim, `videos.list` çağrısı 1 birimdir. Bu proje dört arama yapar; günde iki çalıştırma için yaklaşık 800 arama birimi/gün tüketir (video ayrıntı çağrıları buna az miktarda eklenir). Varsayılan günlük kota genellikle bunun üzerindedir; Google Cloud projenizdeki gerçek kotayı kontrol edin.

API hatası olursa mevcut RSS dosyası korunur. Uygun video bulunamazsa mevcut RSS korunur ve iş akışı başarısız görünmez.
