# KiCad Library & Project Manager 2.9.0 Beta 1

KiCad Library & Project Manager, farklı projelerde kullandığınız elektronik parçaları ortak bir katalogda toplamanızı sağlayan bir Windows masaüstü uygulamasıdır. Örneğin daha önce kullandığınız bir konnektörü üretici parça numarasıyla bulabilir, sembolünü ve footprint’ini inceleyebilir, sonraki şemanızda aynı katalog kaydını kullanabilirsiniz.

## Program nasıl çalışır?

Her parça **aktif katalogda** bir kayıt olarak saklanır. **IPN** parçanın katalog içindeki benzersiz kodudur. **MPN** üreticinin verdiği parça numarasıdır. Aynı kayıtta değer, üretici, tedarikçi kodları ve KiCad kaynaklarına bağlantılar bulunabilir. **Sembol** şemadaki gösterimi, **footprint** kart üzerindeki pad ve yerleşim geometrisini, **3B model** ise parçanın mekanik görünümünü sağlar.

Tipik iş akışı şöyledir: **kataloğu açın → parçayı ekleyin veya projeden aktarın → kaynaklarını kontrol edin → kataloğu KiCad’e bağlayın**. Kayıtlar yerel diskte tutulur. GitHub eşitlemesi, kataloğu başka bilgisayarlara taşımak istediğinizde kullanabileceğiniz ek bir adımdır.

## 1. Kurulum ve ilk açılış

1. Windows’ta Tk desteği olan Python 3.10 veya üzerini kurun. Proje tarama ve KiCad işlemleri için KiCad 10 gerekir.
2. [2.9.0 Beta 1 sürüm sayfasından](https://github.com/donanimkafa/Kicad_Library_Manager/releases/tag/v2.9.0-beta.1) uygulama ZIP’ini indirip tamamını bir klasöre çıkarın. `KiCad_Manager.pyw` ile `kicad_manager/` aynı klasörde bulunmalıdır.
3. **KiCad_Manager.pyw** dosyasını açın. **Klasör seç** ile mevcut katalog klasörünüzü veya yeni katalog için kullanacağınız bir çalışma klasörünü seçin. **Kataloğu aç** düğmesine basın. Boş klasör seçtiyseniz yeni katalog oluşturmayı onaylayın.
4. **Katalog** ekranında aktif kütüphanenin parçaları listelenir. Birden fazla katalog kullanıyorsanız **Kütüphaneler** ekranında hedefi seçip **Aktif et** düğmesine basın. Parça ekleme ve proje aktarımı bu kataloğa yapılır.

Normal açılışta program son çalışma alanını hatırlar. Çalışma klasörü içinde ana katalog `KiCad_Kutuphane/` altında tutulur. Buradaki `parts.sqlite` parça kayıtlarını, `symbols/`, `footprints/` ve `models/` yönetilen çizim ve modelleri içerir. Ek kataloglar `catalogs/` altında kendi dosyalarıyla saklanır. Önceki klasör düzeninden geçişte program mevcut kataloğu merkez klasöre kopyalar; sonraki düzenlemeler merkezdeki kopyaya yazılır.

## 2. Kataloğa parça ekleme

### Elinizde parça bilgileri varsa

**Katalog → Parça ekle** ile formu açın ve hedef kategoriyi seçin. İlk kategorinizi **Kategoriler → Kategori ekle** ile oluşturabilirsiniz. Parçanın değerini ve sembolünü girin. Sembol referansı `Kütüphane:Sembol` biçimindedir; örneğin `Device:R`. Footprint giriyorsanız aynı biçimi kullanın. Varsa MPN, üretici, teknik özellikler ve tedarikçi kodlarını ekleyip **Kaydet** düğmesine basın. Yeni kayda bir IPN atanır.

**Tedarikçiden bilgi almak için** formdaki LCSC, Mouser veya DigiKey alanının yanındaki **Ara** düğmesini kullanın. Sonucu seçip **Ürün bilgilerini forma aktar** dediğinizde ürünün kodu ve MPN’si forma gelir; üretici, açıklama ve veri sayfası gibi boş alanlar mevcut ürün bilgileriyle doldurulur. **Footprint öner** ürünün kılıfına göre kurulu KiCad kütüphanelerinde aday arar. Önerinin pad dizilimini ve ölçülerini kontrol edip formu kaydedin.

Ürünü henüz seçmediyseniz doğrudan **Tedarikçi Arama** ekranında MPN, kod veya açıklamayla arayın. **Tümü** üç kaynağı birlikte arar. **Parça formuna aktar** eşleşen kaydı açar veya yeni kayıt için form hazırlar. LCSC araması anahtar gerektirmez. Mouser ve DigiKey için **API Ayarları** ekranını kullanın. Kaydedilen bilgiler Windows hesabınıza bağlı olarak şifrelenir. Boş alanlarda `MOUSER_API_KEY`, `DIGIKEY_CLIENT_ID` ve `DIGIKEY_CLIENT_SECRET` ortam değişkenleri kullanılır. Ürün fotoğraflarını görüntülemek için uygulamanın Python ortamına Pillow kurabilirsiniz (`python -m pip install Pillow`).

### Elinizde bir KiCad projesi varsa

1. **Projeler → Proje tara** ile `.kicad_pro` dosyasını seçin. Ana şema otomatik belirlenemezse projenin ana `.kicad_sch` dosyasını gösterin. Tarama sonuçlarında kullanılan parçalar ve aktif katalogdaki eşleşme adayları görünür.
2. Bir satıra çift tıklayarak adayın ticari bilgilerini ve çizimlerini karşılaştırın. Örneğin iki direnç aynı değer ve footprint’e sahip olsa bile toleransları farklı olabilir. Sembol veya footprint farklı bir adla kaydedilmişse **Tarama işlemleri → Geometriyle tara** ile çizim üzerinden aday arayın.
3. Tek parça için satıra sağ tıklayıp **Veritabanına aktar** seçeneğini kullanın. Toplu aktarımda satırları işaretleyip **İşaretlenenleri aktar** düğmesine basın. Kategori ve footprint filtreleri birlikte çalışır. Aktarıma yalnızca o anda görünen işaretli satırlar girer.
4. Hedef kategoriyi seçin veya yeni bir ad yazın. Gerekirse **Bilgileri düzenle** ile eksikleri tamamlayın. **Aktarımı incele** ekranında hangi IPN, sembol ve footprint’in yeniden kullanılacağını, hangilerinin oluşturulacağını kontrol edin. Kırık bağlantı onarımlarını ve çizim varyantlarını satır bazında onaylayıp **Aktar / eşleştir** ile işlemi tamamlayın. Atlanan parçaların gerekçeleri sonuçta gösterilir.

**Çizimler nereden gelir?** Aktarımda kurulu bir KiCad kütüphanesine doğrudan bağlanan parçalar, o kütüphaneyi kullanmaya devam eder. Böyle bir katalog başka bilgisayarda açıldığında aynı kütüphanenin aynı takma adla erişilebilir olması gerekir. Dosyaları katalogla birlikte paylaşmak istiyorsanız aktarım sırasında **Seçilen global dosyaları merkeze bir kez al** seçeneğini kullanın. Uyumlu mevcut dosyalar sonraki aktarımlarda yeniden kullanılır.

**Kaynak projeyi katalogla çalışır hale getirmek için** eşleşmeleri onayladıktan sonra projeyi kaydedip KiCad’i kapatın ve **Proje kopyası oluştur** düğmesine basın. Kataloğa aktarım parça kayıtlarını günceller; bu ayrı adım, onaylanan parçaları katalog IPN’lerine bağlayan bir **proje kopyası** üretir. Kopyadaki HTML raporunu ve önce/sonra ERC–DRC sonuçlarını inceleyin. Yalnızca PCB’si bulunan bir projeden footprint kurtarmak için **Yerel onarım** seçeneğini kullanın.

## 3. Kaydı kontrol etme ve KiCad’de kullanma

**Katalog** ekranında IPN, MPN, değer veya tedarikçi koduyla arayın. Bir parçayı seçtiğinizde sağ panelde bilgileri ve önizlemeleri görünür. **Kaynaklar** sekmesi kayıtlı referansları gösterir. **Kaynak eksik** filtresi sembol, footprint veya 3B model alanlarından en az biri boş olan kayıtları bulur. Dolu bir referansın gösterdiği dosyanın erişilebilirliğini denetlemek için **Kütüphaneler → Kütüphane araçları → Kütüphane kontrolü** yolunu kullanın.

Önizlemeyi büyütmek için çift tıklayın. **Ctrl + fare tekerleği** imlecin bulunduğu noktaya yakınlaştırır; sürükleyerek görüntüyü kaydırabilirsiniz. **Sığdır** çizimin tamamını gösterir, **Esc** büyük görünümü kapatır. Sembol ve footprint önizlemeleri için Inkscape’in `inkscape.com` dosyası PATH üzerinde veya standart Windows kurulum klasöründe bulunmalıdır.

Kataloğu şemada kullanmak istediğinizde bilgisayara **64 bit SQLite3 ODBC Driver** kurun. KiCad kapalıyken **Kütüphaneler** ekranında ilgili kataloğu seçip **KiCad bağlantıları → Bu PC’ye global bağla** komutunu çalıştırın. KiCad’i yeniden açın ve sembol seçicide parçayı IPN’siyle arayın. Mevcut bir projenin kendi kütüphane tabloları eski konumları gösteriyorsa aynı menüdeki **KiCad projesine bağla** komutuyla o projeyi güncelleyin.

## 4. Kataloğu başka bilgisayara taşıma

**Tek seferlik taşıma** için **Kütüphaneler → Kütüphane araçları → Taşınabilir ZIP oluştur** komutunu kullanın. Bu paket başlatıcıyı, uygulama modüllerini ve katalog dosyalarını birlikte içerir. Alıcı bilgisayarda ZIP’i çıkarıp uygulamayı açın. Kataloğu KiCad’de kullanacaksanız o bilgisayarda da global bağlantıyı kurun.

**Düzenli paylaşım** için **GitHub** ekranını kullanın. Eşitleme, seçtiğiniz depodaki `kicad_catalog/` paketini yerel katalogla karşılaştırır. Pakette SQLite veritabanı ile yönetilen semboller, footprintler ve 3B modeller bulunur.

1. Git’i kurun. **GitHub** ekranında depo adresini girip **Adresi kaydet** düğmesine basın. Hesap profilini görmek, oturum açmak veya arayüzden depo oluşturup klonlamak için GitHub CLI (`gh`) gerekir. Yerel klon oluşturmak katalog eşitlemesi için isteğe bağlıdır.
2. **Depo ve paketi kontrol et** ile depo erişimini ve paket dosyalarının durumunu görün. İlk paketi oluşturmak için kataloğun bulunduğu bilgisayarda **Kataloğu gönder** komutunu kullanın.
3. Alıcı bilgisayarda hedef kataloğu açın, KiCad’i kapatın ve **Güncellemeleri al** düğmesine basın. Bir güncelleme varsa kaynak depoyu, yerel katalog yolunu ve etkilenecek dosyaları kontrol edip **Güncellemeyi uygula** seçeneğini kullanın.
4. İki tarafta da değişiklik varsa **Sürümleri karşılaştır** ile aktif katalog dışında bir klasör seçin. GitHub sürümü burada ayrı bir kopyaya indirilir; yerel kayıtlarla dosya ve parça alanı farklarını inceleyebilirsiniz. Son başarılı eşitleme zamanı GitHub ekranında görünür.

Herkese açık bir GitHub **projesinden parça almak** için kategori içindeki parça editöründe **Parça içe aktar → GitHub’dan proje al** yolunu kullanın. Bu işlem seçtiğiniz şemadan parçaları içe aktarır. Bir kataloğu iki bilgisayar arasında güncel tutmak için yukarıdaki katalog eşitleme adımlarını izleyin.

## Geliştiriciler için

[KiCad_Manager.pyw](KiCad_Manager.pyw) uygulamayı başlatır. [kicad_manager/](kicad_manager/) altında katalog hazırlama ve kayıt işlemleri, proje tarama ve onarma, tedarikçi sorguları ve GitHub eşitlemesi bulunur. [Testleri](tests/) depo kökünden `python -B -m unittest discover` komutuyla çalıştırabilirsiniz.
