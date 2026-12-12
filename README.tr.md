# Formatlas

[English](README.md) · **Türkçe**

**Dosyalar, istediğin biçimde.**

Formatlas, görsel, video, ses, PDF, belge, disk ve arşiv işlerini tek bir Windows x64 masaüstü uygulamasında toplar. Tüm çalışma alanları ve yardımcı araçlar daraltılabilir sol menü üzerinden aynı pencere içinde açılır; bölümler arasında geçiş yaparken kuyruklar ve ayarlar açık oturum boyunca korunur.

- **Windows x64 için indir:** [En son sürüm (`Formatlas-Setup.msi`)](https://github.com/eneeeskaraca/Formatlas/releases/latest)
- **Tamamen yerel işleme:** Hesap, abonelik veya bulut yüklemesi gerekmez. Yalnızca çevrimiçi özellikler (Video indir ve Güncelleme denetimi) internet kullanır.
- **Kaynak dosyaları korur:** Orijinal dosyaların üzerine asla yazılmaz; ad çakışmalarında yeni çıktılar otomatik numaralandırılır.
- **Türkçe ve İngilizce arayüz:** Ayarlar’dan yeniden başlatmaya gerek kalmadan anında dil değiştirilebilir.

---

## Çalışma Alanları ve Yardımcı Araçlar

| Bölüm | Neler yapabilir? |
| --- | --- |
| **Görseller** | HEIC, kamera RAW, PNG, WebP, AVIF, SVG, ICO, hareketli GIF toplu dönüştürme, boyutlandırma, döndürme, iyileştirme, boyut sınırı |
| **Video ve ses** | Dönüştürme, kesme, hızlı kesme, bölme, birleştirme, karıştırma, ses ekleme, kare çıkarma, slayt videosu, vokal/müzik ayırma, tersten kaydetme, efektler, altyazı, etiket ve kapak |
| **PDF ve belgeler** | Birleştirme, bölme, görselden PDF, kayıpsız sıkıştırma, AES-256 parola, sayfa görselleştirme, gömülü görsel çıkarma, Word/Excel/HTML/TXT/Markdown, CAJ/KDH, e-kitap |
| **Arşiv** | ZIP, RAR ve 7z toplu açma (parola destekli); ZIP ve 7z oluşturma |
| **Dönüştürme Tarifleri** | Kaydedilebilir görsel iş akışları (WebP/JPG/PNG, uzun kenar, metadata silme, numaralandırma, ZIP/klasör) + Dosya Gezgini sağ tık menüsü |
| **Pano Görseli** | Uygulamanın her yerinden `Ctrl+V` ile ekran görüntüsü yapıştırma, canlı ölçülü kırpma, WebP kaydetme veya kayıtlı tarife gönderme |
| **Logo Paketi** | Saydam kenar kırpma, düz arka plan kaldırma, açık/koyu ve 16 px önizleme, renkli SVG + PNG + 16/32 px favicon + 7 boyutlu ICO ZIP paketi |
| **Metadata Temizle** | JPG, JPEG ve PNG dosyalarında seçilebilir toplu metadata temizleme (EXIF, XMP, IPTC, yorum, metin alanları, ICC, yön) |
| **Oynatıcı** | Ses ve altyazı kanalı seçimi, oynatma hızı, kare kare inceleme, PNG kare kaydetme ve kesme işaretleyicileri |
| **Ekran kaydı** | Tüm Windows masaüstünü kare hızı, imleç görünürlüğü ve isteğe bağlı mikrofonla MP4 kaydetme |
| **Video indir** | Herkese açık tek video bağlantılarından en yüksek kalite / 1080p / 720p / 480p veya MP3 ses indirme |
| **Disk aktar** | Korumasız DVD-Video, Blu-ray (`BDMV`/ISO/sürücü) ve müzik CD’lerini yerel video veya kayıpsız WAV/FLAC olarak aktarma |
| **Toplu yeniden adlandır** | Canlı önizleme, çakışma denetimi, bul/değiştir, ön/son ek, harf biçimi, uzantı, numaralandırma, manuel sıralama ve geri alma |
| **Metni seslendir** | Yazılan/yapıştırılan metinleri veya toplu TXT dosyalarını yüklü Windows sesleriyle PCM WAV’a dönüştürme |

---

## Görseller

- **Geniş biçim desteği:** `HEIC`/`HEIF`, `JPG`, `JPEG`, `PNG`, `WebP`, `AVIF`, `BMP`, `TIFF`, `GIF`, `TGA` ve `ICO` dosyalarını `JPG`, `JPEG`, `PNG`, `WebP`, `AVIF`, `BMP`, `TIFF`, `GIF`, `TGA`, `ICO` veya `SVG` (PNG kaynaklı) olarak kaydeder.
- **Kamera RAW desteği:** `DNG`, `CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `ORF`, `RW2`, `PEF` ve diğer RAW dosyalarını sensör verisinden 8 bit sRGB olarak kamera beyaz dengesi ve çekim yönüyle açar; okunabilen EXIF ve GPS bilgilerini isteğe bağlı korur.
- **PNG → SVG:**
  - *Birebir · PNG gömülü*: piksel verisini, saydamlığı, bit derinliğini ve renk profilini kayıpsız gömer.
  - *Renkli vektör* ve *Siyah-beyaz vektör*: VTracer ile düzenlenebilir SVG yolları üretir.
- **Kalite ve dosya boyutu üst sınırı:** JPG, JPEG, WebP ve AVIF için kalite ayarı ve piksel ölçülerini koruyarak hedef **KiB üst sınırına** sığan en yüksek kaliteyi otomatik seçme.
- **Toplu boyutlandırma, döndürme ve aynalama:** Orijinal boyut, piksel sınırları (otomatik genişlik/yükseklik) veya yüzde ile en-boy oranı koruma ve küçük görselleri büyütmeme; `90°`, `180°`, `270°` döndürme ve yatay/dikey aynalama.
- **Görseli iyileştir:** Parlaklık, kontrast, doygunluk, gama, keskinlik ve otomatik ton aralığı ayarları; yan yana canlı önce/sonra önizlemesi.
- **Saydamlık, animasyon ve simgeler:**
  - PNG, WebP, AVIF, TIFF, TGA ve ICO’da saydamlığı korur; JPEG ve BMP’de beyaz zemin uygular.
  - GIF, APNG, WebP ve AVIF animasyonlarının karelerini ve gösterim sürelerini hareketli GIF çıktısında korur.
  - `16`, `24`, `32`, `48`, `64`, `128` ve `256` px olmak üzere 7 boyutlu tek Windows `.ico` dosyası oluşturur.
- **Metadata ve renk profilleri:** EXIF yönünü otomatik düzeltir ve uyumlu ICC renk profillerini korur; çekim bilgilerini (EXIF/GPS) korumak isteğe bağlıdır (varsayılan olarak kopyalanmaz).
- **Kuyruk verimliliği:** Sürükle-bırak, klasör ekleme, ada/boyuta/tarihe göre sıralama, `.fmtqueue` kuyruk kaydetme ve açma, canlı süre ve CPU/GPU göstergeli **eşzamanlı iş sayısı**, işlem sonunda **bildirim** veya iptal edilebilir 30 saniyelik **bilgisayarı kapatma**.
- **Dahili HEIC çözücü:** Ücretli Windows HEVC eklentisi gerekmez.

---

## Dönüştürme Tarifleri

- Hazır **Paylaşıma hazırla** tarifi görselleri WebP’ye çevirir, uzun kenarı en fazla `1600 px` yapar (küçük görselleri büyütmez), EXIF ve XMP bilgilerini kaldırır, ICC profilini korur ve tüm çıktıları tek ZIP dosyasında toplar.
- Kendi tariflerinizi kaydedin: WebP, JPG veya PNG biçimi, kalite, uzun kenar sınırı, seçilebilir EXIF/XMP/ICC kaldırma, sıra numaralandırma ve ZIP veya klasör çıktısı.
- **Sağ tıkta kullan** ile herhangi bir kayıtlı tarifi Windows Dosya Gezgini’ne sabitleyin; desteklenen görsel veya klasörde **Formatlas tarifini uygula** seçildiğinde tarif doğrudan çalışır.

---

## Pano Görseli

- Formatlas’ta metin kutuları dışındayken **`Ctrl+V`** ile ya da sol menüden **Pano Görseli → Panodan yapıştır** ile ekran görüntüsünü veya kopyalanan görseli doğrudan yükleyin.
- Önizleme üzerinde sürükleyerek canlı `G × Y px` ölçüsüyle kırpma alanı seçin; **Kırpmayı sıfırla** ile tüm görsele dönün.
- **WebP olarak kaydet** ile anında kaydedin (varsayılan konum `Resimler / Formatlas`, üzerine yazmaz) veya **Tarife gönder** ile **Paylaşıma hazırla** ya da kayıtlı bir tarifinize aktarın.

---

## Logo Paketi

- Bir PNG logo seçin veya bırakın; saydam kenar boşlukları otomatik kırpılır.
- **Düz arka planı saydam yap** seçeneği, logoyu çevreleyen tek renkli zemini kenarları temiz tutarak kaldırır.
- Açık ve koyu zemin önizlemesiyle birlikte birebir `16 px` simge önizlemesi sunar.
- Seçtiğiniz renkli vektör **SVG**, saydam **PNG**, `16 px` ve `32 px` **favicon PNG** dosyaları ve 7 boyutlu Windows **ICO** çıktısını tek ZIP dosyasına yazar.

---

## Metadata Temizle

- `JPG`, `JPEG` ve `PNG` dosyalarında piksel verisini yeniden kodlamadan, PNG saydamlığını ve animasyon karelerini koruyarak toplu metadata temizler.
- **EXIF**, **XMP**, **IPTC**, **yorumlar**, **PNG metin alanları** ve diğer gömülü bloklar ayrı ayrı seçilebilir.
- Görüntünün ekrandaki görünümünü korumak için ICC profili ve EXIF yön bilgisi varsayılan olarak korunur (istenirse **Tümünü seç** ile kaldırılabilir).
- Sonuç tablosu her dosyadan temizlenen bilgi türlerini listeler; çıktılar `-temiz` ekiyle ayrı kaydedilir.

---

## Video ve ses

Paketle gelen [FFmpeg](https://ffmpeg.org/) (FFmpeg, FFprobe, FFplay) ile çalışır:

- **Video biçimleri:** `MP4`, `MKV`, `MOV`, `WebM`, `AVI`, `WMV`, `MPG`, `3GP`, `FLV`, `SWF`, `RM`, `TS`, `MTS`, `M2TS`, `OGV`, hareketli `GIF` ve `M3U8` (ayarlanabilir parça süreli HLS oynatma listesi; tamamlanmış yerel M3U8 listeleri kaynak olarak da açılabilir).
- **Ses biçimleri:** `MP3`, `M4A` (AAC veya kayıpsız ALAC), `AAC`, `WAV`, `FLAC`, `Ogg`, `Opus`, `WMA`, `AMR`, `AC-3`, `DTS`, `MMF`, `MP2`, `M4R`, `WavPack` ve `MKA`; videolardan doğrudan ses çıkarma.
- **BIK ve MIDI desteği:** BIK video/ses akışlarını okur; `MID`/`MIDI` dosyalarını Windows sesleri veya yerel `SF2`, `SF3`, `DLS` enstrüman bankalarıyla dönüştürür (kesme, bölme, birleştirme ve karıştırma dahil).
- **Ayrıntılı kodlama ayarları:** Video/ses kodlayıcıları, kalite, çözünürlük, çerçeve oranları (`16:9`, `9:16`, `4:3`, `1:1`, `21:9` — sığdırma/kırpma/esnetme), kare hızı, ana kare aralığı, bit hızları, örnekleme, örnek biçimi/bit derinliği, kanal düzeni ve ses seviyesi.
- **Donanım hızlandırma:** H.264, HEVC ve AV1 için NVIDIA NVENC, Intel Quick Sync, AMD AMF ve Windows Media Foundation (ekran kartı ve sürücü desteğine bağlıdır).
- **Dosya boyutu sınırı:** H.264 MP4 ve MKV için `MiB` veya kaynak yüzdesi bazında iki geçişli hedef boyut kodlaması.
- **Cihaz ve çıktı profilleri:** Hazır MP4 cihaz profilleri (iPhone ve iPad, iPod, PSP, BlackBerry, Zune) ve kullanıcı tarafından kaydedilen **Çıktı profilleri** — birden fazla profili işaretleyerek tek çalıştırmada birden fazla çıktı üretebilirsiniz.
- **Düzenleme ve toplu işlemler:**
  - **Dönüştür**, **Kes** (başlangıç/bitiş aralığı), **Hızlı kes** (yeniden kodlamadan akış kopyalama), **Parçalara böl** (süreye veya dosya boyutuna göre).
  - **Uç uca birleştir** (video klipleri arasına fotoğraf ekleme, başlık/hazırlayan **Giriş kartı**, parça bazında **Parçalar arası sessizlik** ve uyumlu akışlar için **Yeniden kodlamadan birleştir**).
  - **Sesleri karıştır**, **Videoya ses ekle** (mevcut sesi değiştirme veya kaynak sesleri koruma, ses/video yineleme).
  - **Videodan kare çıkar** (seçili an, düzenli aralıklar veya aralıktaki tüm doğal kareler — PNG, JPG, JPEG, WebP, BMP, TIFF).
  - **Görsellerden video oluştur** (sıralı görsellerden ayarlanabilir süreli ve isteğe bağlı arka plan müzikli video).
  - **Vokal ve müziği ayır** (yerel Demucs ile 2 kanal vokal/eşlik veya 4 kanal davul/bas/vokal/diğer — 44,1 kHz stereo 24 bit WAV veya FLAC).
  - **Tersten kaydet** (videonun tamamı veya seçili aralığı, senkronize ses kanallarıyla).
  - **Medya kanallarını ayır** (görüntü, ses ve altyazı parçalarını ayrı ayrı çıkarma, metin altyazıları için zaman aralığı desteği).
  - **Etiket ve kapak düzenle** ile **Kapak görselini çıkar** (MP3, FLAC, M4A, MP4, MOV, MKV, MKA — yeniden kodlamadan).
  - **Hasarlı dosya kurtarma** denemesi.
- **Efektler, katmanlar ve altyazılar:**
  - Hız (`0,25×`–`4×`, ses perdesini koruyarak), döndürme, aynalama, ses/görüntü gürültü azaltma, açılış/kapanış geçişleri, yankı.
  - **Renk ve keskinlik** (parlaklık, kontrast, doygunluk, gama, keskinlik, hafif iyileştir, siyah-beyaz, sepya, negatif) ve **sarsıntı giderme** (`libvidstab`).
  - **Arka plan sesi** (karıştırma veya değiştirme, ses seviyesi, yineleme, **Klasörden rastgele** sıralı seçim).
  - Kırpma, logo silme ve çoklu zaman aralıklı bulanıklaştırma için **Videoda seç**; görsel filigran için **Videoda konumlandır** (genişlik, opaklık, köşe veya özel konum).
  - `SRT`, `ASS`, `SSA`, `VTT` veya gömülü metin altyazılarını görüntüye işleme (yazı boyutu, renkler, kenar kalınlığı) ya da MP4, MOV, MKV ve WebM’de seçilebilir altyazı kanalı olarak saklama.
- **Kuyruk yönetimi:** `.fmtqueue` kuyruk kaydetme/açma, eşzamanlı işler, geçen süre + CPU/GPU göstergesi, işlem bitince bildirim veya iptal edilebilir 30 saniyelik kapatma.

---

## Oynatıcı

- Yerel video veya ses dosyalarını doğrudan ya da medya kuyruğundan açın.
- Ses ve altyazı kanalları arasında geçiş yapın, oynatma hızını (`0,5×`–`2×`) ayarlayın, kare kare ilerleyin, ekrandaki kareyi PNG olarak kaydedin ve **Kes** / **Hızlı kes** için başlangıç-bitiş işaretleyin.

---

## PDF ve belgeler

- **PDF birleştir** (isteğe bağlı otomatik kayıpsız sıkıştırmayla).
- **Sayfaları ayır / seç** (tekil sayfalar ve aralıklar, ör. `1-3, 5`).
- **Görsellerden PDF:** Sıralı görselleri seçilebilir DPI değeriyle çok sayfalı PDF’ye dönüştürün.
- **Kayıpsız PDF sıkıştırma** (parolalı PDF’lerde korumayı sürdürür).
- **PDF parolası:** AES-256 açılış parolası ekleyin veya bilinen parolayı kaldırın.
- **Sayfa ve görsel çıkarma:** PDF sayfalarını seçilebilir çözünürlükte PNG/JPG kaydedin veya gömülü JPEG görsellerini çıkarın.
- **Metin ve Ofis aktarımı:** Seçilebilir PDF metnini `TXT`, `HTML`, düzenlenebilir `DOCX` veya `XLSX` (algılanan tablolar ayrı sayfalarda) olarak kaydedin.
- **Yerel Markdown (`MD`):** `DOCX`, `PPTX`, `XLSX`, `XLS`, `PDF`, `HTML`, `CSV`, `TXT`, `EPUB` ve `IPYNB` dosyalarını tamamen çevrimdışı Markdown’a dönüştürün.
- **Ofis, CAJ ve E-kitap:**
  - `DOCX`/`DOC` belgelerini kurulu Microsoft Word veya LibreOffice ile `PDF` (ve eski `DOC`) yapın; eski `XLS` dosyalarını doğrudan yazın.
  - `CAJ` ve `KDH` belgelerini paketle gelen `caj2pdf` ile çevrimdışı `PDF` yapın.
  - **E-kitap dönüştür:** Korumasız kitapları kurulu veya taşınabilir Calibre ile `EPUB`, `MOBI`, `AZW`, `AZW3`, `KEPUB`, `PDF`, `DOCX`, `FB2`, `TXT`, `RTF` biçimlerine çevirin.

---

## Arşiv

- `ZIP`, `RAR` ve `7z` arşivlerini (isteğe bağlı parolayla) çakışma oluşturmayan ayrı klasörlere toplu çıkarın.
- Alt klasörleri ve boş klasörleri koruyarak `ZIP` ve `7z` arşivleri oluşturun.

---

## Ekran kaydı

- Tüm Windows masaüstünü seçilebilir kare hızı, imleç görünürlüğü, kayıt klasörü ve isteğe bağlı mikrofon girişiyle `MP4` olarak kaydedin.

---

## Video indir

- Herkese açık tek bir video bağlantısından **En yüksek kalite**, `1080p`, `720p`, `480p` veya yalnızca **MP3 ses** olarak indirin (`yt-dlp` ve FFmpeg paketle gelir). Varsayılan klasör `İndirilenler / Formatlas`’tır.

---

## Disk aktar

- Korumasız **DVD-Video** (sürücü, `VIDEO_TS` veya ISO) — otomatik ana başlık veya manuel başlık numarası.
- Korumasız **Blu-ray** (sürücü, `BDMV` veya ISO) — otomatik en uzun oynatma listesi seçimi.
- Standart **müzik CD’si** (sürücü veya `CUE`/`BIN`) — parça parça aktarım, kayıpsız `WAV` ve `FLAC` dahil.

---

## Metni seslendir

- Metin yazın, yapıştırın veya `TXT` dosyalarını toplu ekleyin (UTF-8, BOM’lu UTF-16/UTF-32 ve Windows Türkçe kodlaması desteklenir).
- Windows’ta kurulu seslerden seçim yapın, okuma hızını ve ses seviyesini ayarlayın; uzun metinler tek bir PCM `WAV` dosyasında birleştirilir.

---

## Toplu yeniden adlandır

- Dosya veya klasör ekleyin; **temel ad**, **bul ve değiştir**, **ön ek**, **son ek**, **harf biçimi**, **uzantı** ve **sıra numarası** kurallarını birlikte kullanın.
- Dosya sırasını değiştirin, işlem öncesi yeni adları ve çakışma/geçersiz ad uyarılarını görün; pencere açıkken son işlemi tek tıkla **geri alın**.

---

## Ayarlar, Windows Entegrasyonu ve Güncellemeler

- **Tema:** Açık, Koyu (AMOLED siyah) veya Windows temasını izle.
- **Dil:** Windows dilini izle (varsayılan), `Türkçe` veya `English` — yeniden başlatma olmadan tüm açık çalışma alanları, menüler, bildirimler ve sağ tık komut adları anında güncellenir.
- **Varsayılan çıktı klasörü:** Tüm araçlar için ortak kayıt klasörü belirleyin.
- **Başlangıç ve bildirim alanı:** Açılış ekranını seçin (veya son kullanılan bölüm), Windows ile otomatik başlatın, bildirim alanında küçültülmüş başlatın. Küçültme işlemleri arka planda sürdürür; kısayola tekrar tıklandığında mevcut pencere öne gelir.
- **Dosya Gezgini sağ tık menüsü:** Ayarlar’dan tek tıkla videolarda **Formatlas ile çevir**, görsel ve klasörlerde **Formatlas tarifini uygula** komutlarını açıp kapatın.
- **Doğrulanmış uygulama içi güncellemeler:** Güncellemeleri elle denetleyin veya arka planda otomatik indirmeyi açın. Kurulu sürümler SHA-256 doğrulamalı Windows Installer (`.msi`) ile güncellenir; **Kapat ve güncelle** tıklandığında güncelleme bitince Formatlas otomatik olarak yeniden açılır.

---

## Kurulum ve Kaldırma

### Windows Kurulum Paketi (Önerilen)
1. [En son sürümden](https://github.com/eneeeskaraca/Formatlas/releases/latest) `Formatlas-<sürüm>-Setup.msi` dosyasını indirin.
2. Kurulumu tamamlayıp Başlat menüsünden veya masaüstünden **Formatlas**’ı açın.
3. Kaldırmak için **Ayarlar → Uygulamalar → Yüklü uygulamalar → Formatlas → Kaldır** yolunu kullanın. Kaldırıcı açık ve bildirim alanındaki pencereleri kapatır; güncelleme kopyalarını, ayarları, sağ tık komutlarını ve başlangıç kaydını temizler (kişisel dosyalarınıza dokunmaz).

### Taşınabilir ZIP
- `Formatlas-<sürüm>-windows-x64.zip` arşivini çıkarıp `Formatlas.exe` dosyasını açın (`_internal` klasörünü yanında tutun).

### İsteğe Bağlı Harici Araçlar
- **E-kitap dönüştürme:** Kurulu veya taşınabilir [Calibre](https://calibre-ebook.com/).
- **Vokal ve müzik ayırma:** Yerel [Demucs](https://github.com/facebookresearch/demucs) ortamı.
- **MIDI enstrüman bankaları:** Yerel [FluidSynth](https://www.fluidsynth.org/) (`SF2`/`SF3`/`DLS`).

---

## Komut Satırı (CLI)

PowerShell veya Komut İstemi üzerinden toplu çalıştırma (CLI dilini geçici olarak belirlemek için `FORMATLAS_LANGUAGE=tr` veya `en` kullanabilirsiniz):

```powershell
# Görseller
python -m formatlas --cli "C:\Fotograflar\foto.heic" --format jpg --quality 90
python -m formatlas --cli "C:\Fotograflar" --format png --width 1920 --output "C:\Ciktilar"
python -m formatlas --cli "C:\Gorseller\logo.png" --format svg --svg-mode color

# Video ve ses
python -m formatlas --media convert "C:\Medya\klip.mov" --format mp4 --codec hevc --size 1280 720
python -m formatlas --media trim "C:\Medya\klip.mp4" --format mp4 --start 5 --end 18
python -m formatlas --media frames "C:\Medya\klip.mp4" --format png --frame-mode interval --frame-interval 0.5
```

---

## Lisans ve Üçüncü Taraf Bileşenler

Formatlas, [Enes Karaca](https://github.com/eneeeskaraca) tarafından geliştirilmiştir. Formatlas’ı faydalı bulduysanız GitHub’da yıldız verebilirsiniz.

- **Formatlas kaynak kodu:** [MIT Lisansı](LICENSE) altında yayınlanmıştır.
- **Paketlenen Windows sürümleri**, kendi lisanslarına tabi açık kaynaklı üçüncü taraf bileşenleri içerir:
  - [FFmpeg 9.1 Full](https://github.com/FFmpeg/FFmpeg/tree/74e4393595) ([Gyan derlemeleri](https://www.gyan.dev/ffmpeg/builds/)) — GNU GPL v3
  - [Qt 6.12.0](https://download.qt.io/official_releases/qt/6.12/6.12.0/single/) ve [Qt for Python / PySide6 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/) — GNU LGPL v3
  - [Pillow](https://pillow.readthedocs.io/), [pillow-heif / libheif](https://pillow-heif.readthedocs.io/), [rawpy / LibRaw](https://pypi.org/project/rawpy/), [VTracer](https://pypi.org/project/vtracer/), [pypdf](https://pypi.org/project/pypdf/), [pikepdf](https://pypi.org/project/pikepdf/), [pdfplumber](https://pypi.org/project/pdfplumber/), [pypdfium2](https://pypi.org/project/pypdfium2/), [libarchive-c](https://pypi.org/project/libarchive-c/), [caj2pdf](https://github.com/rwv/caj2pdf-rust) ve [yt-dlp](https://github.com/yt-dlp/yt-dlp)

Tüm üçüncü taraf lisans metinleri ve bildirimler paket içinde `_internal/formatlas/assets/THIRD_PARTY_NOTICES.txt` dosyasında yer alır.
