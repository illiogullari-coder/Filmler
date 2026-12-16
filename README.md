# Nostalji Arşivi — Netflix Tarzı Film/Dizi RSS 7.0 (BoardBlog renkleri)

YouTube Data API v3 ile Türkçe dublaj ibareli film ve dizi videolarını bulur ve yalnızca `rss.xml` üretir. Her kayıt, BoardBlog forum temasının koyu cilt renkleriyle (`#19283C` kart, `#F5C542` vurgu, `#F1F5FA` yazı, `#A8B7CC` ikincil yazı) çizilmiş Netflix tarzı bir kart içerir: üstte duyarlı 16:9 sandbox'lı YouTube oynatıcı, altında tür etiketi, başlık, rozetler, gerçek verilerden kurulmuş kısa tanıtım metni, varsa yükleyicinin özeti ve "Video Bilgileri" listesi. İçerikte "Netflix" adı veya logosu kullanılmaz.

## 7.0 sürümünde ne değişti

**Tasarım:** Kırmızı/siyah Netflix paleti yerine temanın kendi CSS değişkenleri (`--page`, `--ink`, `--link`, `--muted`, `--line`, `--green`) kullanılır; kart BoardBlog koyu, mavi ve turuncu cildin hangisi açıksa onun renklerine bürünür. Değişkenlerin ardındaki yedek değerler BoardBlog koyu cildidir (`#19283C` kart, `#F5C542` vurgu). Gerçek tema CSS'iyle Chromium'da 360 / 768 / 1280 px genişliklerde ölçüldü: oynatıcı kutuya 0/0 ofsetle oturuyor, oran 16:9, yatay taşma yok.

**Tema çakışması (kritik hata düzeltmesi):** Tema `.post-body iframe.BLOG_video_class` için `margin:10px 0`, `aspect-ratio:16/9` ve köşe yuvarlama tanımlar. Mutlak konumlu oynatıcı bundan etkilenip kutusundan 10 px kayıyordu. Iframe artık satır içi `margin:0; border-radius:0; aspect-ratio:auto; min-height:0` ile bunları sıfırlar.

**Güvenlik:** Iframe'e `sandbox`, `referrerpolicy`, `allow` listesi ve `youtube-nocookie.com` eklendi; video kimliği `^[A-Za-z0-9_-]{11}$` ile doğrulanır, tüm metin kaçışlıdır. Konu gövdesinde tek URL vardır: iframe `src`. Başlık, kanal adı ve özetten tüm adresler, alan adları ve e-postalar temizlenir; doğrulayıcı gövdede ikinci bir URL, bağlantı, görünen metinde adres, betik veya `javascript:` bulursa dosyayı yazmaz.

**SEO (Yoast):** Başlık `Ad [Bölüm] Türkçe Dublaj İzle` (≤ 60). Her kayıt için Media RSS alanları: `media:description` (≤ 155 karakter, anahtar ifadeyi içerir), `media:keywords` (ilk sıra odak anahtar ifade, en çok 6) ve `media:thumbnail`. Gövdede `h2`, "… Özeti" ve "Video Bilgileri" alt başlıkları bulunur.

**İçerik:** Yalnızca YouTube'un döndürdüğü veriler kullanılır (ad, süre, HD, yükleme tarihi, kanal, başlıktaki `(yıl)`, yükleyici özeti). Tanıtım cümlesi üç farklı kalıptan kimlik özetine göre seçilir; uydurma yorum yoktur.

**Düzeltilen hatalar (v6'ya göre):**
- `CIVIL`, `LIVI` gibi BÜYÜK HARFLİ sözcükler Romen rakamı sanılıp büyük harf kalıyordu; artık yalnızca geçerli rakamlar (II, XIV) korunur. `SPIDER-MAN` → `Spider-Man`.
- "Dedektif şüpheliyi **takip eder**…" gibi olay örgüsü cümleleri "takip et" reklamı sanılıp siliniyordu; reklam eşleşmesi kelime sınırlıdır.
- `youtu.be/…`, `bit.ly/…`, `goo.gl/…` bağlantıları özette kalıyordu.
- "Türkçe Dublaj Full Film İzle" gibi SEO satırları ve virgüllü anahtar kelime yığınları özetten ayıklanır.
- Özet kırpılınca sınırı 1 karakter aşabiliyor, cümle sonu tam sınırda ise kaçırılıyordu.
- Yinelenen kayıt tespiti: "5. Bölüm" ve "Bölüm 5" artık aynı bölümdür; Türkçe olmayan harfli başlıklar birbirine karışmaz.
- Yalnızca gürültüden oluşan başlıklar ("Türkçe Dublaj Full Film HD") "İsimsiz Yapım" olarak yayımlanmıyor, atlanıyor.
- `BOLUM`, `DIZI` gibi ASCII yazılmış büyük harfli başlıklar dizi olarak tanınır.
- `P1DT2H` gibi gün içeren süreler 0 sayılıyordu.
- Saniyelik hız sınırı (`rateLimitExceeded`) günlük kota sanılıp aramayı bitiriyordu; artık bekleyip yeniden denenir. Yalnızca `quotaExceeded`/`dailyLimitExceeded` aramayı sonlandırır.
- Geçersiz tarihte `datetime.now()` çıktıyı her çalıştırmada değiştiriyordu; sabit değere çevrildi (gereksiz commit yok).
- Arama artık sunucu tarafında `videoEmbeddable`, `videoSyndicated` ve film sorgularında `videoDuration=long` ile süzülür (kota harcamadan daha isabetli aday).

## İçerik kapsamı ve filtreler

- Yıl/dönem filtresi yoktur; yerli ve yabancı yapımlar aranır.
- Dublaj ibaresi başlıkta aranır; açıklamada yalnızca ilk 600 karakterde ve başlık "altyazılı" demiyorsa kabul edilir.
- Film ve dizi bölümü en az 60 dk (`FILM_MIN_SECONDS`/`SERIES_MIN_SECONDS`, tüm aramalar `videoDuration=long`); video herkese açık, işlenmiş, gömülebilir, canlı yayın değil ve Türkiye'de oynatılabilir olmalı.
- En fazla 200 kayıt, en yeni yüklenen önce.
- Özet: temizlenmiş açıklama en az 70 karakter ve 10 kelime ise gösterilir; yoksa özet bölümü hiç çıkmaz.

## Kurulum

1. ZIP içeriğini deponun köküne çıkarın (`generate_rss.py`, `rss.xml`, `tests/`, `.github/`, `.nojekyll` kökte olmalı).
2. YouTube Data API v3 etkin bir API anahtarı oluşturun.
3. **Settings → Secrets and variables → Actions** altında `YOUTUBE_API_KEY` secret'ını ekleyin.
4. GitHub Pages'i `main` / `(root)` olarak açın.
5. **Actions → Update Film-Dizi RSS → Run workflow** ile ilk çalıştırmayı yapın.
6. Feed: `https://illiogullari-coder.github.io/Filmler/rss.xml`

Depoda eskiden `__pycache__` commit edildiyse bir kez temizleyin: `git rm -r --cached __pycache__ tests/__pycache__`

## Blogger/BoardBlog botu için notlar

- Gövde hem `<description>` hem `<content:encoded>` içindedir; bot hangisini okursa okusun oynatıcı gelir.
- **Kart görünümü (`CARD_PALETTE`):** Varsayılan `"netflix"` (koyu kart, kırmızı vurgu). Kart yalnızca düz renk ve basit CSS kullanır (`var()`, `clamp()`, `position` yok), bilgiler `<table>` içindedir; forum stilleri silerse bile okunur kalır. Eski BoardBlog tema renkleri için `CARD_PALETTE = "forum"` yapın.
- **Bot uyumu:** Aktarım botu (`rssboardblog`, Apps Script) HTML'i izin listesiyle temizler: `style`/`class` silinir, yalnızca etiketler geçer. Bu yüzden kart etiket yapısıyla da düzgün görünecek şekilde kurulmuştur (`<h2>/<h3>`, `<blockquote>`, `<table>`, `<p>`); botun `Code.gs` dosyasını değiştirmek gerekmez. Netflix renkleri yalnızca stilleri koruyan okuyucularda görünür.
- **Kapak resmi (`ITEM_THUMBNAIL`):** Bot, gövdede resim yoksa feed'deki `media:thumbnail` görselini başa ekler ve oynatıcıyla çift görünür. Varsayılan `False`: feed'e küçük resim yazılmaz. RSS okuyucularda önizleme görseli isterseniz `True` yapın.
- **Oynatıcı (`PLAYER_MODE`):** Varsayılan `"theme"` modunda gövdede iframe yoktur; tek satır düz `https://www.youtube.com/watch?v=ID` metni bulunur ve BoardBlog temasının kendi betiği (`app_min.js`) onu `iframe.BLOG_video_class` oynatıcısına çevirir (tam genişlik, mobilde 16:9). Forum içe aktarırken `style`/`class` sildiği için bu yol tema dosyalarına dokunmadan çalışır. Eski, kendi kendine yeten sandbox'lı iframe için `generate_rss.py` içinde `PLAYER_MODE = "iframe"` yapın.
- SEO alanları `media:description` (arama açıklaması), `media:keywords` (etiket/anahtar kelime) ve `media:thumbnail` (kapak; konu gövdesinde görsel/URL yoktur, bu alan yalnızca RSS'tedir) içindedir. Bunlar RSS'e eklenmiş standart Media RSS alanlarıdır; botunuz okumuyorsa yok sayılır ve gövde bozulmaz. Botun bunları Blogger "arama açıklaması" ve etiket alanlarına yazması için bot kodunda okunması gerekir.
- `<category>` sırası değişmedi: ilki tür (Film/Dizi), ikincisi `Türkçe Dublaj`.

## API kotası

`search.list` çağrısı 100 birimdir. 10 sorgu × en fazla 2 sayfa ≈ 2.000 birim; `videos.list` (≤ 1.200 kimlik, 50'şerli) ≈ 24 birim. 12 saatte bir çalışma, üst sınırda yaklaşık 4.048 birim/gün tüketir; varsayılan günlük 10.000 birimin altındadır. Manuel çalıştırmalar eklenir.

## Bilinen teknik sınırlar

- YouTube, ses dilini ve dublaj kalitesini güvenilir bir alan olarak vermez; sistem başlık/açıklamadaki açık ibareye dayanır. Yanlış etiketli videolar %100 elenemez.
- YouTube araması platformun tamamını taramaz; "tüm filmler" garanti edilemez.
- Film/dizi ayrımı sezgiseldir (başlık ifadeleri, süre, arama oyları); çok nadir yanlışlar olabilir.
- `embeddable=true`, videonun sonradan silinmeyeceğini garanti etmez; silinenler sonraki çalıştırmada elenir.
- Açıklama resmî film özeti olmayabilir; oyuncu/yönetmen gibi bilgiler yalnızca yükleyici yazdıysa yer alır.
- BÜYÜK HARFLİ başlıkta noktasız `I` içeren Türkçe sözcükler (ör. `KIZ`), Türkçe harf içermiyorsa İngilizce kuralıyla `Kiz` olur; sözlük olmadan ayırt edilemez.
- 60 karakter kuralı teknik bir sınırdır; arama sıralaması garantisi değildir.
- Blogger/BoardBlog'un kendi içerik temizleyicisi satır içi CSS'i kısıtlarsa kart sadeleşir, ancak iframe çalışır.

## Yerel test

```bash
python -m unittest discover -s tests -v
```
Yalnızca Python 3.10+ standart kütüphanesi gerekir (Actions: 3.12).
