# Nostalji Film ve Dizi YouTube RSS

1990'dan günümüze (2026 dahil) yabancı filmler ve dizi bölümleri için YouTube arama sonuçlarından tek bir RSS 2.0 akışı üretir.

## Kurallar
- Film ve her bir dizi bölümü en az 90 dakika olmalıdır.
- Türkçe dublaj aramaları ve HD/Full HD ifadeleri önceliklidir.
- En fazla 100 kayıt tutulur; yeni kayıtlar geldikçe en eski kayıtlar çıkarılır.
- Aynı YouTube videosu tekrar eklenmez. Filmler ayrıca başlık benzerliğine göre yinelenmeye karşı filtrelenir.
- Diziler farklı bölüm/video kimlikleriyle ayrı ayrı eklenebilir.
- RSS öğesinde başlık, video iframe'i ve varsa video açıklamasından alınan özet bulunur.
- Başlıklar 60 karakterle sınırlandırılır.
- GitHub Actions 12 saatte bir çalışır.
- Üretilen yayın dosyası yalnızca `rss.xml` olur. Diğer dosyalar üretim betiği ve GitHub Actions yapılandırmasıdır.

## GitHub Pages
1. Dosyaları deponun kök dizinine yükleyin.
2. Settings > Pages > Deploy from a branch bölümünde `main` ve `/ (root)` seçin.
3. Actions sekmesinden `Update YouTube RSS` iş akışını bir kez elle çalıştırın.
4. RSS adresi: `https://KULLANICI.github.io/DEPO-ADI/rss.xml`

## Önemli doğrulama sınırı
YouTube arama sonuçları tek başına yapım yılını, Türkçe dublajı, HD görüntü kalitesini veya yayın hakkını kesin doğrulamaz. Arama terimleri bu özellikleri hedefler; otomatik keşif hatalı sonuçlar da getirebilir. Yalnızca yayıncının hak sahibi olduğu, lisansladığı veya paylaşılmasına izin verdiği içerikleri kullanın.

YouTube arama erişimi değişebilir. Bir çalıştırmada yeni uygun sonuç bulunamazsa önceki geçerli RSS korunur.
