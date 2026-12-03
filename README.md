# KiCad Library & Project Manager 2.8 Beta

Windows’ta ZIP’in tamamını çıkarıp **KiCad_Manager.pyw** dosyasını aç. `kicad_manager` klasörü başlatıcının yanında kalmalı. Mevcut kataloğunun klasörünü seçerek devam edebilirsin. Uygulama Python 3.10 veya üzeri ve Tk desteği ile çalışır. KiCad işlemleri için KiCad 10, veritabanı kütüphanesini KiCad’de kullanmak için 64 bit SQLite3 ODBC Driver gerekir.

## Ana kütüphane klasörü

Program seçilen çalışma klasöründe `KiCad_Kutuphane` klasörünü oluşturur. Açılırken mevcut katalog için bir kopya alır. Yeni eklemeler ve aktarımlar merkezdeki kopyaya yazılır.

| Konum | İçerik |
|---|---|
| `KiCad_Kutuphane/symbols/` | Ana kataloğun şema sembolleri (`.kicad_sym`) |
| `KiCad_Kutuphane/footprints/` | Ana kataloğun footprint kütüphaneleri (`.pretty`) |
| `KiCad_Kutuphane/models/` | Ana kataloğun 3D model dosyaları |
| `KiCad_Kutuphane/parts.sqlite` | Ana kataloğun parça kayıtları |
| `KiCad_Kutuphane/catalogs/` | Ek kataloglar. Her biri kendi sembol, footprint ve model klasörüne sahip. |

KiCad’i kapatıp **Kütüphaneler → Bu PC’ye global bağla** komutunu çalıştır. KiCad açıldığında katalog ve kaynak dosyalar merkezden okunur. Her ek kataloğu seçerek ayrı bağlayabilirsin. Mevcut proje tablolarındaki eski yolları **KiCad projesine bağla** komutuyla güncelle. Eksik kaynak dosyalar **Kütüphane kontrolü** ekranında görünür.

**Tek parça** için Projeler ve Eşleştirme sekmesindeki satıra sağ tıkla ve **Veritabanına aktar** seçeneğini kullan. **Toplu aktarım** için kutuları işaretleyip **İşaretlenenleri aktar** düğmesine bas. Başlıktaki kutu, görünür satırları işaretler veya işaretlerini kaldırır.

Açılan pencerede bir kategori seç veya yeni ad yaz. **Aktarımı incele** her parça için IPN, sembol, footprint ve 3D kararını gösterir. **Bilgileri düzenle** seçeneğiyle önce MPN, üretici ve diğer alanları düzenleyebilirsin. Toplu aktarımda tüm işaretli gruplar seçilen kategoriye gider. Atlanan satırların gerekçesi sonuçta gösterilir.

Proje listesindeki **Kategori** ve **Footprint** filtreleri birlikte kullanılabilir. Sağ tık menüsünden satırın kategorisine veya footprintine göre de filtreleyebilirsin. Toplu aktarım görünen işaretleri kapsar.

## Dosya ve parça tekrarını önleme

- Uyumlu mevcut IPN, sembol ve footprint bağlantıları yeniden kullanılır. Çizimleri farklı adla kayıtlı yönetilen kaynaklar da karşılaştırılır. Globalde başka adla kayıtlı çizimler için **Geometriyle tara** komutunu kullanabilirsin.
- Standart veya özel global bir dosya doğrudan bağlanabilir. Diğer bilgisayarlarda bu kaynağın da aynı KiCad takma adıyla bağlı olması gerekir. **Seçilen global dosyaları merkeze bir kez al** seçeneği, paylaşım için gereken kopyayı oluşturur ve sonraki aktarımlarda aynı çizimi yeniden kullanır.
- Kırık DB bağlantılarını onarmak ve farklı çizim veya 3D yerleşimini ayrı bir footprint olarak kaydetmek için inceleme ekranında ilgili satırı işaretle. Ticari kimlik veya mevcut IPN’nin sağlam çizimleri çelişiyorsa satırda gerekçe görünür.
- Kaynak proje değişiklikleri **Proje kopyası oluştur** adımıyla ayrı bir kopyaya uygulanır. Şema yoksa footprint kurtarma için **Yerel onarım** kullanılabilir.
- Bu akışa **Projeler ve Eşleştirme** sekmesinden veya kategorideki **KiCad projesinden parça al** düğmesinden girilir. Eski doğrudan GitHub içe aktarma ekranı ayrı çalışır. GitHub projesinde de aynı kuralları kullanmak için projeyi yerele alıp tarat.
- Aktarım yedeği SQLite veritabanını ve güncellenen dosyaların eski sürümlerini içerir. Yalnız mevcut IPN’lerle eşleştirme yapılırsa katalog yedeği oluşmaz.

| Bölüm | İlgili dosyalar |
|---|---|
| Başlangıç, sekmeler ve parça editörü | `app.py`, `main_window.py`, `catalog_ui.py` |
| Katalog, IPN ve kaynak dosyalar | `catalog_store.py`, `catalog_data.py`, `catalog_assets.py`, `catalog_import.py` |
| Aktarım penceresi ve isteğe bağlı düzenleme | `transfer_ui.py` |
| Şema ve PCB tarama | `project_files.py`, `projects_ui.py` |
| Parça eşleştirme ve geometri | `matching.py`, `geometry.py`, `global_index.py`, `compare_ui.py` |
| Yerel onarım ve proje kopyası | `project_repair.py`, `project_migration.py`, `native.py` |
| Global KiCad kurulumu ve taşınabilir ZIP | `library_tables.py`, `catalog_paths.py`, `portable.py`, `libraries_ui.py` |
| Önizlemeler | `previews.py`, `kicad_assets.py` |
| GitHub | `github.py`, `catalog_sync.py`, `github_files.py`, `github_ui.py` |

**Kütüphaneler → Taşınabilir ZIP oluştur** seçeneği, başlatıcıyı ve modülleri katalog dosyalarıyla birlikte paketler.

## GitHub katalog eşitleme

`kicad_catalog/` klasörü SQLite veritabanını, yönetilen çizimleri ve 3B modelleri birlikte taşır. Mevcut depodaki eski SQLite aktarımını yükseltmek için kaynak bilgisayardan V2.8 ile **Kataloğu gönder** komutunu çalıştır. İndirmeden önce KiCad’i kapat. Yeni bilgisayarda ilk indirmeden sonra **Bu PC’ye global bağla** komutunu kullan. Kataloğun doğrudan bağlandığı harici global kütüphaneler her bilgisayarda aynı KiCad adıyla erişilebilir olmalıdır.
