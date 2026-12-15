# KiCad Library Manager 2.9.0 Beta 2

KiCad Library Manager, farklı projelerde kullandığınız elektronik parçaları ortak bir katalogda toplamanızı sağlayan bir Windows masaüstü uygulamasıdır. Örneğin daha önce kullandığınız bir konnektörü üretici parça numarasıyla bulabilir, sembolünü ve footprint’ini inceleyebilir, sonraki şemanızda aynı katalog kaydını kullanabilirsiniz.

## İlk kullanım

1. Windows'ta Tk desteğiyle Python 3.10 veya üstünü kurun. KiCad'e bağlantı için KiCad 10 kullanın.
2. [Sürümler](https://github.com/donanimkafa/Kicad_Library_Manager/releases) sayfasından kaynak ZIP'ini indirin ve tamamını çıkarın. Uygulamayı **KiCad_Manager.pyw** dosyasına çift tıklayarak veya `python KiCad_Manager.pyw` komutuyla başlatın.
3. **Klasör seç → Çalışma alanını aç** ile verileriniz için bir klasör belirleyin. İlk kez kullanıyorsanız boş bir klasör seçin.
4. **Kütüphaneler → Yeni kütüphane** menüsünden bir tür seçin. Bir kütüphaneye çift tıklamak onu etkinleştirir ve Katalog ekranını açar.

| İhtiyaç | Kütüphane türü | Dosya |
|---|---|---|
| Parçaları üretici, sipariş kodu ve teknik özellikleriyle takip etmek | Katalog | `parts.sqlite` ve `.kicad_dbl` |
| KiCad sembollerini düzenlemek | Şematik | `.kicad_sym` |
| Footprint ve 3B model bağlantılarını yönetmek | Footprint | `.pretty` içindeki `.kicad_mod` dosyaları |

**Yükseltme öncesinde** çalışma klasörünün tamamını yedekleyin. Bu sürüm yerel kütüphane yönetimine odaklanır. Önceki sürümdeki GitHub eşitleme, proje onarma ve revizyon karşılaştırma ekranları bu pakette bulunmuyor.

## Katalog ve Tüm Parçalar

**Katalog** yalnızca aktif kütüphaneyi gösterir. **Tüm Parçalar** çalışma alanındaki katalogları, sembolleri ve footprint'leri birlikte tarar. Aynı kod farklı kütüphanelerde ayrı satırlarda görünür. Kaynak kütüphane adına göre filtreleyebilir ve **Kaynağında düzenle** ile aktif kataloğu değiştirmeden kayıt açabilirsiniz. Arşivdeki kayıtlar salt okunurdur.

**Muadil bul** direnç ve kondansatörler için nominal değer, footprint ve kayıtlı teknik özellikleri karşılaştırır. Eksik bilgiler ayrıca belirtilir. Sonuçlar ön eleme içindir. Kullanımdan önce üretici veri sayfasını kontrol edin. Boş listede **Muadil demosunu dene** ile örnek veriler üzerinde çalışabilirsiniz.

### V2.9 hızlı işlemler

- **Ctrl+K** ile Tüm Parçalar ekranında aramaya geçin. Kategori, üretici, kütüphane ve favori filtreleri sıfırlanır. Arama metni seçili gelir.
- **Ctrl+tıklama** ile tek tek, **Shift+tıklama** ile aralık seçin. Liste odaktayken **Ctrl+A** görünen sonuçları seçer.
- **Sağ tıklama** ile IPN, MPN veya footprint kopyalayın. **Ctrl+C** seçilen satırları IPN, MPN, değer ve footprint sütunlarıyla tabloya yapıştırılabilir biçimde kopyalar.
- **Yıldız** tek parçanın favori durumunu değiştirir. **Ctrl+D** seçimi favorilere ekler. Hepsi zaten favoriyse seçim favorilerden çıkarılır. **Favoriler** düğmesi listeyi süzer.
- Favoriler bu bilgisayarda kullanıcıya özel tutulur. Kütüphane yolu ve parça koduyla eşleştiği için taşınan kütüphanelerin favorilerini yeniden seçmeniz gerekebilir.


## Çalışma alanı

Yeni çalışma alanının varsayılan konumu masaüstünde `KiCad_Calisma_Alani/` klasörüdür. Başlangıçta dört boş klasör ve alanı tanıtan `.kpm_workspace` dosyası bulunur. Aşağıdaki örnek, kütüphane ve parçalar eklendikten sonraki düzeni gösterir.

```text
KiCad_Calisma_Alani/
├── symbols/
│   └── Sensorler.kicad_sym
├── footprints/
│   └── Sensorler.pretty/
│       └── Sensor_A.kicad_mod
├── models/
│   └── Sensor_A.step
└── catalogs/
    └── default/
        ├── parts.sqlite
        ├── ParcaKatalogu.kicad_dbl
        ├── symbols/
        ├── footprints/
        └── models/
```

Bir `.kicad_sym` dosyası birden fazla sembol içerir. Bir `.pretty` klasörü bir footprint kütüphanesidir ve içindeki her `.kicad_mod` bir footprint’tir. Footprint, ilgili STEP veya WRL model dosyasına referans verebilir. Üst düzey üç klasör bağımsız kütüphaneler içindir. Kütüphane satırına çift tıklayarak sembol veya footprint ekleyebilir, parça bilgilerini düzenleyebilir ve kayıt silebilirsiniz. Pad ve çizim geometrisini düzenlemek için ilgili KiCad editörünü kullanın.

İlk katalog oluşturulduğunda uygulama `catalogs/default/` altında parça veritabanını ve KiCad için ODBC bağlantısını tanımlayan `.kicad_dbl` dosyasını yazar. Kataloğa kopyalanan çizimler ve modeller o kataloğun kendi klasörlerinde tutulur. Sonraki kataloglar `catalogs/<kimlik>/` altında açılır. Görünen adları ve aktif katalog seçimi çalışma alanındaki `kataloglar.local.json` dosyasında saklanır. Eski `KiCad_Kutuphane/` düzenindeki kataloglar mevcut konumlarından açılabilir.

## Kataloğa parça ekleme

**Katalog → Parça ekle** ile formu açın. Parçanın değerini ve sembolünü girin. Sembol referansı `Kütüphane:Sembol` biçimindedir; örneğin `Device:R`. Footprint giriyorsanız aynı biçimi kullanın. Varsa MPN, üretici, teknik özellikler ve tedarikçi kodlarını ekleyip **Kaydet** düğmesine basın. Yeni kayda bir IPN atanır.

**Tedarikçiden bilgi almak için** formdaki LCSC, Mouser veya DigiKey alanının yanındaki **Ara** düğmesini kullanın. Sonucu seçip **Ürün bilgilerini forma aktar** dediğinizde ürünün kodu ve MPN’si forma gelir; üretici, açıklama ve veri sayfası gibi boş alanlar mevcut ürün bilgileriyle doldurulur. **Footprint öner** ürünün kılıfına göre kurulu KiCad kütüphanelerinde aday arar. Önerinin pad dizilimini ve ölçülerini kontrol edip formu kaydedin.

Ürünü henüz seçmediyseniz doğrudan **Tedarikçi Arama** ekranında MPN, kod veya açıklamayla arayın. **Tümü** üç kaynağı birlikte arar. **Parça formuna aktar** eşleşen kaydı açar veya yeni kayıt için form hazırlar. LCSC araması anahtar gerektirmez. Mouser ve DigiKey için **API Ayarları** ekranını kullanın. Kaydedilen bilgiler Windows hesabınıza bağlı olarak şifrelenir. Boş alanlarda `MOUSER_API_KEY`, `DIGIKEY_CLIENT_ID` ve `DIGIKEY_CLIENT_SECRET` ortam değişkenleri kullanılır. Ürün fotoğraflarını görüntülemek için uygulamanın Python ortamına Pillow kurabilirsiniz (`python -m pip install Pillow`).

## Kaydı kontrol etme ve KiCad’de kullanma

**Katalog** ekranında IPN, MPN, değer veya tedarikçi koduyla arayın. Bir parçayı seçtiğinizde sağ panelde bilgileri ve önizlemeleri görünür. **Kaynaklar** sekmesi kayıtlı referansları gösterir. **Kaynak eksik** filtresi sembol, footprint veya 3B model alanlarından en az biri boş olan kayıtları bulur. Dolu bir referansın gösterdiği dosyanın erişilebilirliğini denetlemek için **Kütüphaneler → İşlemler → Kütüphane kontrolü** yolunu kullanın.

Önizlemeyi büyütmek için çift tıklayın. **Ctrl + fare tekerleği** imlecin bulunduğu noktaya yakınlaştırır; sürükleyerek görüntüyü kaydırabilirsiniz. **Sığdır** çizimin tamamını gösterir, **Esc** büyük görünümü kapatır. Sembol ve footprint önizlemeleri için Inkscape’in `inkscape.com` dosyası PATH üzerinde veya standart Windows kurulum klasöründe bulunmalıdır.

Kataloğu şemada kullanmak istediğinizde bilgisayara **64 bit SQLite3 ODBC Driver** kurun. KiCad kapalıyken **Kütüphaneler** ekranında ilgili kataloğu seçip **KiCad bağlantıları → Bu PC’ye global bağla** komutunu çalıştırın. KiCad’i yeniden açın ve sembol seçicide parçayı IPN’siyle arayın.

## Kataloğu başka bilgisayara taşıma

**Tek seferlik taşıma** için **Kütüphaneler → İşlemler → Taşınabilir ZIP oluştur** komutunu kullanın. Bu paket başlatıcıyı, uygulama modüllerini ve katalog dosyalarını birlikte içerir. Alıcı bilgisayarda ZIP’i çıkarıp uygulamayı açın. Kataloğu KiCad’de kullanacaksanız o bilgisayarda da global bağlantıyı kurun.

Bir yerel sembol veya footprint kütüphanesi seçtiğinizde aynı ZIP komutu seçilen kütüphaneyi paketler. Sembollerin kullandığı yerel footprint’ler, footprint’lere bağlı yerel semboller ve bunların başvurduğu çalışma alanı modelleri pakete girer. Bağlı bir sembol başka bir sembolden türetilmişse temel sembolü de eklenir. Harici bağımlılık veya KiCad yol ayarı gerekiyorsa ayrıntıları paketteki `KURULUM.txt` dosyasında bulabilirsiniz.

## Geliştiriciler için

[KiCad_Manager.pyw](KiCad_Manager.pyw) uygulamayı başlatır. [kicad_manager/](kicad_manager/) altında katalog hazırlama ve kayıt işlemleri, yerel kütüphane yönetimi ve tedarikçi sorguları bulunur. [Testleri](tests/) depo kökünden `python -B -m unittest discover` komutuyla çalıştırabilirsiniz.
