# KiCad Library & Project Manager 2.9.0 Beta 1

KiCad projelerindeki parçaları yerel bir katalogda toplayın, tedarikçi kodlarını bulun ve sembol, footprint ve 3B model bağlantılarını inceleyin.

## Kurulum ve ilk açılış

1. [GitHub sürümlerinden](https://github.com/donanimkafa/Kicad_Library_Manager/releases) uygulama ZIP’ini indirin ve Windows’ta bir klasöre çıkarın. `KiCad_Manager.pyw` ve `kicad_manager` klasörü yan yana olmalı.
2. **KiCad_Manager.pyw** dosyasını açıp mevcut kataloğunuzu veya yeni bir çalışma klasörünü seçin.
3. Kataloğu KiCad içinde kullanmak için KiCad’i kapatıp **Kütüphaneler → KiCad bağlantıları → Bu PC’ye global bağla** seçeneğini çalıştırın.

Uygulama Tk destekli Python 3.10 veya üzeriyle çalışır. KiCad işlemleri için KiCad 10, veritabanı kütüphanesi için 64 bit SQLite3 ODBC Driver gerekir. Sembol ve footprint önizlemelerinin oluşturulması için Inkscape’in `inkscape.com` dosyası PATH üzerinde veya standart Windows kurulum klasöründe bulunmalıdır.

## Parça kataloğu

Açılışta aktif kütüphanedeki tüm parçalar listelenir. IPN, MPN, değer veya tedarikçi koduyla arayın. Kategori, üretici ve kaynak durumuna göre filtreleyebilirsiniz. **Kaynak eksik**, sembol, footprint veya 3B model alanlarından en az biri boş olan kayıtları gösterir.

Bir satır seçtiğinizde sağda parça bilgileri, çizim önizlemeleri ve tedarikçi kodları açılır. **Kaynaklar** sekmesi kayıtlı referansları gösterir. **Parçayı düzenle** seçili kaydı açar. **Parça ekle** yeni bir taslak başlatır. **İçe aktar** ile bir KiCad projesi seçip tarayabilirsiniz.

### Çizimleri inceleme

Sağ paneldeki sembol, footprint ve 3B model önizlemeleri kartın boyutuna sığar. Footprint önizlemesinde referans ve değer yazıları gizlenir. Böylece küçük parçaların padleri daha belirgin görünür, çok pinli parçaların dış hatları da görünümde kalır.

| Büyük görünümde işlem | Kontrol |
|---|---|
| Önizlemeyi aç / kapat | Önizlemeye çift tıklayın / **Esc** |
| İmlecin bulunduğu noktaya yakınlaş veya uzaklaş | **Ctrl + fare tekerleği** |
| Ortadan yakınlaş veya uzaklaş | **+** veya **−** |
| Görüntüyü kaydır | Sürükleyin veya kaydırma çubuklarını kullanın. Tekerlek dikey, **Shift + tekerlek** yatay kaydırır. |
| Çizimin tamamına dön | **Sığdır** |

## Tedarikçi arama

Parça formunda **LCSC**, **Mouser** veya **DigiKey** alanının yanındaki **Ara** düğmesine basın. Arama öncelikle MPN’yi, ardından tedarikçi kodunu veya parça değerini kullanır. **Ürün bilgilerini forma aktar** seçilen tedarikçi kodunu ve MPN’yi yazar. Üründe bulunan üretici, açıklama ve veri sayfası boş alanlara aktarılır. Değer boşsa MPN kullanılır. Kurulu KiCad kütüphanesinde tek bir uyumlu sembol bulunursa sembol, varsayılan footprint ve varsa 3B model forma eklenir. Çizimleri kontrol edip **Kaydet** düğmesine basın.

Bağımsız **Tedarikçi Arama** ekranında **Parça formuna aktar** ile eşleşen katalog kaydını açabilir veya yeni kayıt oluşturabilirsiniz. Yeni tedarikçi kaydında IPN üretimi MPN’yi temel alır. Var olan parçanın IPN’si korunur.

Ürün fotoğrafları için uygulamayı çalıştıran Python ortamında `python -m pip install Pillow` komutunu çalıştırın.

Arama sonucunda bir ürün seçip **Footprint öner** düğmesine basın. Uygulama ürünün kılıf bilgisinden veya açıklamasından kurulu KiCad footprint kütüphanesinde aday arar. Önizlemede pad dizilimini ve ölçüleri kontrol edin. Parça formundan arama açtıysanız **Kodu ve footprint’i forma aktar** seçiminizi forma yazar. **Kaydet** ile onaylayın. Bağımsız arama sekmesinde seçilen footprint adını kopyalayabilirsiniz.

**Tedarikçi Arama** sekmesinde bir MPN, tedarikçi kodu veya açıklama girin. **Tümü** üç kaynağı birlikte arar. Açılır listeden tek bir kaynak da seçebilirsiniz. Sonuçlarda tedarikçi kodu, MPN, açıklama ve servisin bildirdiği stok görünür. Bir satır seçerek tedarikçi kodunu kopyalayabilirsiniz.

Ana menüde GitHub’ın altındaki **API Ayarları** sayfasında Mouser Search API anahtarını ve DigiKey Client ID ile Client Secret değerlerini girip **Ayarları kaydet** düğmesine basın. Bilgiler Windows hesabınıza bağlı olarak şifrelenir ve tüm kataloglarda geçerlidir. Bir alanı boş bırakıp kaydederek o değeri silebilirsiniz. Boş alanlar için `MOUSER_API_KEY`, `DIGIKEY_CLIENT_ID` ve `DIGIKEY_CLIENT_SECRET` ortam değişkenleri kullanılır. LCSC araması anahtar gerektirmez.

## Ana kütüphane klasörü

Program seçilen çalışma klasöründe `KiCad_Kutuphane` klasörünü oluşturur. Açılırken mevcut katalog için bir kopya alır. Yeni eklemeler ve aktarımlar merkezdeki kopyaya yazılır.

| Konum | İçerik |
|---|---|
| `KiCad_Kutuphane/symbols/` | Ana kataloğun şema sembolleri (`.kicad_sym`) |
| `KiCad_Kutuphane/footprints/` | Ana kataloğun footprint kütüphaneleri (`.pretty`) |
| `KiCad_Kutuphane/models/` | Ana kataloğun 3D model dosyaları |
| `KiCad_Kutuphane/parts.sqlite` | Ana kataloğun parça kayıtları |
| `KiCad_Kutuphane/catalogs/` | Ek kataloglar. Her biri kendi sembol, footprint ve model klasörüne sahip. |

KiCad’i kapatıp **Kütüphaneler → KiCad bağlantıları → Bu PC’ye global bağla** komutunu çalıştır. KiCad açıldığında katalog ve kaynak dosyalar merkezden okunur. Her ek kataloğu seçerek ayrı bağlayabilirsin. Mevcut proje tablolarındaki eski yolları **KiCad projesine bağla** komutuyla güncelle. Eksik kaynak dosyalar **Kütüphane kontrolü** ekranında görünür.

## Projeden parça aktarımı

**Projeler** sayfasında tek parça için satıra sağ tıklayıp **Veritabanına aktar** seçeneğini kullanın. Toplu aktarım için kutuları işaretleyip **İşaretlenenleri aktar** düğmesine basın. Başlıktaki kutu, görünür satırları işaretler veya işaretlerini kaldırır.

Açılan pencerede bir kategori seç veya yeni ad yaz. **Aktarımı incele** her parça için IPN, sembol, footprint ve 3D kararını gösterir. **Bilgileri düzenle** seçeneğiyle önce MPN, üretici ve diğer alanları düzenleyebilirsin. Toplu aktarımda tüm işaretli gruplar seçilen kategoriye gider. Atlanan satırların gerekçesi sonuçta gösterilir.

Proje listesindeki **Kategori** ve **Footprint** filtreleri birlikte kullanılabilir. Sağ tık menüsünden satırın kategorisine veya footprintine göre de filtreleyebilirsin. Toplu aktarım görünen işaretleri kapsar.

## Dosya ve parça tekrarını önleme

- Uyumlu mevcut IPN, sembol ve footprint bağlantıları yeniden kullanılır. Çizimleri farklı adla kayıtlı yönetilen kaynaklar da karşılaştırılır. Globalde başka adla kayıtlı çizimler için **Tarama işlemleri → Geometriyle tara** komutunu kullanabilirsin.
- Standart veya özel global bir dosya doğrudan bağlanabilir. Diğer bilgisayarlarda bu kaynağın da aynı KiCad takma adıyla bağlı olması gerekir. **Seçilen global dosyaları merkeze bir kez al** seçeneği, paylaşım için gereken kopyayı oluşturur ve sonraki aktarımlarda aynı çizimi yeniden kullanır.
- Kırık DB bağlantılarını onarmak ve farklı çizim veya 3D yerleşimini ayrı bir footprint olarak kaydetmek için inceleme ekranında ilgili satırı işaretle. Ticari kimlik veya mevcut IPN’nin sağlam çizimleri çelişiyorsa satırda gerekçe görünür.
- Kaynak proje değişiklikleri **Proje kopyası oluştur** adımıyla ayrı bir kopyaya uygulanır. Şema yoksa footprint kurtarma için **Yerel onarım** kullanılabilir.
- Bu akışa **Projeler** sayfasından veya kategorideki **Parça içe aktar → KiCad projesinden parça al** seçeneğinden girilir. GitHub projesinde de aynı eşleştirme kurallarını kullanmak için projeyi yerele alıp tarat.
- Aktarım yedeği SQLite veritabanını ve güncellenen dosyaların eski sürümlerini içerir. Yalnız mevcut IPN’lerle eşleştirme yapılırsa katalog yedeği oluşmaz.

## Kaynak kod

Aşağıdaki modüller `kicad_manager/` klasöründedir. Testleri depo kökünden `python -B -m unittest discover` komutuyla çalıştırabilirsiniz.

| Bölüm | İlgili dosyalar |
|---|---|
| Başlangıç, katalog ekranı ve parça editörü | `app.py`, `main_window.py`, `catalog_browser.py`, `part_list.py`, `catalog_ui.py` |
| Tedarikçi araması, ürün kartı ve API ayarları | `suppliers.py`, `supplier_ui.py`, `product_detail.py`, `api_settings.py` |
| Kılıfa göre footprint önerileri | `package_matching.py` |
| Katalog, IPN ve kaynak dosyalar | `catalog_store.py`, `catalog_data.py`, `catalog_assets.py`, `catalog_import.py` |
| Aktarım penceresi ve isteğe bağlı düzenleme | `transfer_ui.py` |
| Şema ve PCB tarama | `project_files.py`, `projects_ui.py` |
| Parça eşleştirme ve geometri | `matching.py`, `geometry.py`, `global_index.py`, `compare_ui.py` |
| Yerel onarım ve proje kopyası | `project_repair.py`, `project_migration.py`, `native.py` |
| Global KiCad kurulumu ve taşınabilir ZIP | `library_tables.py`, `catalog_paths.py`, `portable.py`, `libraries_ui.py` |
| Önizleme üretimi ve büyük görüntüleyici | `previews.py`, `preview_viewer.py`, `kicad_assets.py` |
| GitHub | `github.py`, `catalog_sync.py`, `github_files.py`, `github_ui.py` |

**Kütüphaneler → Kütüphane araçları → Taşınabilir ZIP oluştur** seçeneği, başlatıcıyı ve modülleri katalog dosyalarıyla birlikte paketler.

## GitHub katalog eşitleme

`kicad_catalog/` klasörü SQLite veritabanını, yönetilen sembolleri, footprintleri ve 3B modelleri birlikte taşır. Eşitleme için Git gerekir. Hesap profili, giriş ve arayüzden depo oluşturma veya klonlama işlemleri için GitHub CLI (`gh`) kurulu olmalıdır.

1. **GitHub** sayfasında depo adresini girip **Adresi kaydet** düğmesine basın. **GitHub hesabına bağlan** ile giriş yaptıktan sonra kullanıcı adınızı görebilir ve **Profili aç** ile hesabı kontrol edebilirsiniz.
2. **Depo ve paketi kontrol et** ile deponun okunabildiğini ve katalog paketinin gerekli dosyaları içerdiğini kontrol edin. Sayfa ayrıca bu katalog ve depo için son başarılı eşitleme zamanını gösterir.
3. Kaynak bilgisayarda **Kataloğu gönder** ile ilk paketi yayımlayın veya eski SQLite aktarımını yükseltin. Alıcı bilgisayarda KiCad’i kapatıp **Güncellemeleri al** düğmesine basın. Aktif katalog, kaynak depo ve değişecek dosyaları inceleyip **Güncellemeyi uygula** veya **Vazgeç** seçeneğini kullanın.
4. İki tarafta değişiklik varsa **Sürümleri karşılaştır** ile aktif katalog dışında bir klasör seçin. Uygulama GitHub sürümünü burada yeni bir klasöre kopyalar. Parça alanları ve kütüphane dosyalarındaki farkları inceleyebilirsiniz. Bu işlem yerel kataloğa yazmaz.

Yeni bilgisayarda ilk indirmeden sonra **Bu PC’ye global bağla** komutunu kullanın. Harici global kütüphaneler her bilgisayarda aynı KiCad adıyla erişilebilir olmalıdır. Git ile ayrıca çalışmak için **Yerel klon (isteğe bağlı)** bölümünü kullanabilirsiniz. Klonlama tamamlanıp ayarlar kaydedilemezse **Adresi kaydet** ile tekrar deneyin.
