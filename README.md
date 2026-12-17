# KiCad Library Manager

**2.9.0 Beta 2 · Windows · KiCad 10**

KiCad Library Manager, farklı projelerde kullandığınız elektronik parçaları ortak bir çalışma alanında toplar. Bir parçanın **şematik sembolünü, PCB footprint’ini, 3B modelini ve sipariş kodlarını** aynı kayıttan inceleyebilir, düzenleyebilir ve başka bir tasarımda yeniden kullanabilirsiniz.

Örneğin LCSC’de bulduğunuz bir direncin çizimlerini alabilir, modeli padlere hizalayabilir ve parçayı `100K %1 0805` adıyla kaydedebilirsiniz. Üretici parça numarası ve tedarikçi kodları ayrı alanlarda kalır. Böylece tasarım sırasında parçayı kendi verdiğiniz adla bulabilir, üretim için KiCad’den sipariş kodlarını içeren bir malzeme listesi (BOM) çıkarabilirsiniz.

[Kurulum](#baslangic) · [İlk parça](#ilk-parca) · [Menü rehberi](#menu) · [JLC2KiCadLib](#jlc) · [Projeden aktarım](#projeden-aktar) · [KiCad bağlantısı](#kicad) · [BOM](#bom) · [Sorun giderme](#sorun-giderme)

![Parça Kataloğu ekranında 100K %1 0805 direncinin 3B modeli, sembolü ve footprint’i](docs/images/katalog.png)

*Ekran görüntüleri örnek bir çalışma alanından alınmıştır. DEMO ile başlayan numaralar örnek veridir.*

## Nereden başlamalıyım?

| Elinizde ne var? | İzlenecek yol |
| --- | --- |
| Bir LCSC kodu veya ürün bağlantısı | [Parça ekle → Tedarikçiler → JLC2KiCadLib ile getir](#jlc) |
| Önceden tasarladığınız bir kart | [Projeden Aktar → Proje seç](#projeden-aktar) |
| Üretici parça numarası (MPN), sipariş kodu veya ürün açıklaması | [Tedarikçi Arama → Ara](#tedarikci) |
| KiCad’de hazır bir sembol veya footprint | [Parça ekle → KiCad → Seç](#elle-ekleme) |
| Bir `.kicad_sym` ya da `.kicad_mod` dosyası | [Hedef kütüphaneyi aç → Parça ekle → Parça içe aktar](#elle-ekleme) |
| Kayıtlı bir parça, ancak hangi kütüphanede olduğunu bilmiyorsunuz | [Ctrl+K ile tüm parçalarda ara](#arama) |
| Başka bir bilgisayara taşınacak tasarım veya kütüphane | [Projeye kopyala](#projeye-kopyala) veya [Taşınabilir ZIP oluştur](#tasima) |

<a id="baslangic"></a>

## Kurulum

1. Windows’ta Tk desteği bulunan **Python 3.10 veya üzerini** kurun. PowerShell’de `python -m tkinter` komutunu çalıştırdığınızda küçük bir test penceresi açılmalıdır.
2. **KiCad 10** kurulumunda kullanacağınız sembol, footprint ve 3B model kütüphanelerini ekleyin. Görsel önizlemeler için aşağıdaki gereksinimleri kontrol edin.
3. GitHub’da bu sayfanın ait olduğu sürümü **Code → Download ZIP** ile indirin veya depoyu klonlayın. [Yayımlanan sürümler](https://github.com/donanimkafa/Kicad_Library_Manager/releases) sayfasından indiriyorsanız sürüm numarasını kontrol edin. ZIP’in tamamını bir klasöre çıkarın.
4. [KiCad_Manager.pyw](KiCad_Manager.pyw) dosyasına çift tıklayın. Komut satırından başlatmak için uygulama klasöründe aşağıdaki komutu çalıştırın.

```powershell
python KiCad_Manager.pyw
```

Başlatıcı ile [kicad_manager/](kicad_manager/) klasörünü bir arada tutun. Kendi kütüphaneleriniz için uygulama klasörünün dışında bir çalışma alanı seçin. **Sürüm yükseltmeden önce çalışma alanının tamamını yedekleyin.**

### Hangi özellik için ne gerekiyor?

| Özellik | Gerekenler |
| --- | --- |
| Yerel kütüphane ve SQLite katalog yönetimi | Python ve Tk. Tedarikçi hesabı gerekmez. |
| Sembol ve footprint önizlemeleri | KiCad 10 `kicad-cli` ve Inkscape. `inkscape.com` standart kurulum konumunda veya `PATH` üzerinde olmalı. |
| 3B önizleme, model hizalama ve PCB’den footprint çıkarma | KiCad 10 ile gelen Python ortamı. 3B önizleme için ayrıca `kicad-cli` ve erişilebilir bir model dosyası gerekir. |
| LCSC’den çizim ve STEP alma | İnternet, `kicad-cli` ve [JLC2KiCadLib 1.3.2](https://pypi.org/project/JLC2KiCadLib/1.3.2/). Araç bulunamazsa ilk istekte onayınızla Python ve pip üzerinden uygulamaya özel bir klasöre kurulur. |
| Database Lib’i **KiCad içinde** kullanma | 64 bit **SQLite3 ODBC Driver**. Yalnızca uygulamada katalog oluşturmak ve düzenlemek için bu sürücü gerekmez. |
| Tedarikçi sorguları ve ürün fotoğrafları | İnternet ve kaynağa göre [API ayarları](#tedarikci). Fotoğraflar için isteğe bağlı olarak `python -m pip install Pillow` çalıştırabilirsiniz. |

KiCad farklı bir dizindeyse `KICAD10_BIN_DIR` veya `KICAD_BIN_DIR` ortam değişkenini `kicad-cli.exe` dosyasını içeren `bin` klasörüne ayarlayın.

<a id="ilk-parca"></a>

## İlk çalışma alanı ve ilk parça

**Çalışma alanı**, kütüphanelerinizi sakladığınız ana klasördür. **Katalog** ekranı ise o anda açtığınız kütüphanenin içeriğini gösterir. Bu ekranda çalışmak için veritabanı oluşturmak zorunda değilsiniz.

1. Başlangıçta **Klasör seç → Çalışma alanını aç** yolunu izleyin. İlk deneme için boş bir klasör veya masaüstündeki varsayılan `KiCad_Calisma_Alani` konumunu kullanın.
2. **Kütüphaneler → Yeni kütüphane → Yeni şematik kütüphanesi** ile `Pasifler` adında bir kütüphane oluşturun.
3. Aynı menüden **Yeni footprint kütüphanesi** ile `Pasif_SMD` oluşturun. Bu iki kütüphanenin adları farklı olabilir.
4. **Şematik** sekmesinde `Pasifler` satırına çift tıklayın. **Katalog → Parça ekle** ile formu açın.
5. LCSC kodunuz varsa [JLC aktarımını](#jlc) kullanarak şematik hedefi olarak `Pasifler`, footprint hedefi olarak `Pasif_SMD` seçin. Alternatif olarak [hazır KiCad çizimleriyle elle bir kayıt oluşturun](#elle-ekleme).
6. **Katalog** ekranına dönüp parçayı seçin. **Genel** sekmesinde çizimleri, **Kaynaklar** sekmesinde bağlantıları kontrol edin. Parçayı KiCad’de kullanmak için [kütüphaneleri bağlayın](#kicad).

### Kütüphane türünü seçme

| Sekme | Oluşturma komutu | İçerik ve kullanım |
| --- | --- | --- |
| **Şematik** | Yeni şematik kütüphanesi | Bir `.kicad_sym` dosyasında birden çok sembol ve bunların değerleri, özel alanları, tedarikçi kodları ve footprint bağlantıları tutulur. |
| **Footprint** | Yeni footprint kütüphanesi | Bir `.pretty` klasöründe her fiziksel ayak izi ayrı bir `.kicad_mod` dosyasıdır. Padler, çizimler ve 3B model bağlantıları buradadır. |
| **Database Lib** | Yeni katalog | Kategorileri ve dahili parça numaralarını (IPN) `parts.sqlite` içinde yönetir. `ParcaKatalogu.kicad_dbl` dosyası KiCad’in bu verilere bağlanmasını sağlar. |

**Tümü** sekmesi üç türü birlikte gösterir. Kütüphane adına göre arama yapabilir ve durum filtresi kullanabilirsiniz. Kütüphaneyi etkinleştirmek için satıra çift tıklayın, **Enter** tuşuna basın veya **Katalogda aç** düğmesini kullanın. **Aktif** etiketi uygulamada çalıştığınız kütüphaneyi, renkli nokta ise [KiCad global kayıt durumunu](#kicad) gösterir.

![Kütüphaneler ekranında tür sekmeleri, yeşil ve kırmızı bağlantı noktaları ve Yeni kütüphane menüsü](docs/images/kutuphaneler.png)

<a id="menu"></a>

## Sol menü ve sekmeler

| Menü | Ne zaman kullanılır? |
| --- | --- |
| **Katalog** | Aktif kütüphanedeki parçaları listelemek, **Parça ekle** ile yeni bir kayıt oluşturmak veya **Düzenle** ile mevcut kaydı açmak için. |
| **Tüm Parçalar** | Çalışma alanındaki şematik sembollerini ve sembol atanmış veritabanı kayıtlarını birlikte aramak için. **Kaynağında düzenle** aktif kütüphaneyi değiştirmeden ilgili kaydı açar. |
| **Tedarikçi Arama** | LCSC, Mouser ve DigiKey’de ürün bulmak, ürün bilgilerini forma taşımak ve uygun footprint adaylarına bakmak için. |
| **Kütüphaneler** | Kütüphane oluşturmak, etkinleştirmek, KiCad’e bağlamak, kontrol etmek, projeye kopyalamak veya paketlemek için. |
| **Projeden Aktar** | Yerel bir KiCad tasarımında kullanılan parçaları seçerek kendi kütüphanelerinize almak için. |
| **API Ayarları** | Mouser ve DigiKey erişim bilgilerini kaydetmek için. |
| **Genel arama** | **Ctrl+K** ile tüm kütüphanelerde arama başlatmak için. |

**Tüm Parçalar** ekranında sembol ve bağlı footprint tek satırda görünür. Farklı kaynaklardaki iki kayıt aynı MPN’yi taşısa bile ayrı satırlarda kalır. Bağımsız footprint’lere **Kütüphaneler → Footprint** üzerinden ulaşabilirsiniz.

<a id="jlc"></a>

## LCSC koduyla sembol, footprint ve 3B model alma

**Katalog → Parça ekle → Tedarikçiler** sekmesini açın. Mevcut bir parçayı tamamlamak için **Katalog → Düzenle → Tedarikçiler** yolunu kullanın.

1. **LCSC kodu** alanına `C25804` biçiminde tek bir kod veya kodla biten bir LCSC ürün bağlantısı girin.
2. **JLC2KiCadLib ile getir** düğmesine basın veya LCSC alanında **Enter** tuşunu kullanın. Yan taraftaki **Ara** düğmesi ürün bilgilerini sorgular.

![Tedarikçiler sekmesinde LCSC kodunun altında bulunan JLC2KiCadLib ile getir düğmesi](docs/images/tedarikciler.png)

3. Açılan sayfada **Şematik**, **Footprint** ve **3B model** önizlemelerini inceleyin. **Büyüt** ile ayrıntıları kontrol edin. Hazır dosyalar seçili gelir. Yalnızca istediklerinizi işaretli bırakın veya **Tümünü seç** düğmesine basın. Model padlerden kaymışsa aktarım öncesinde [Hizala](#hizalama) düğmesini kullanın.
4. Aşağıdaki iki hedeften birini seçin. İhtiyacınız olan kütüphane yoksa ilgili satırdaki **+ Yeni kütüphane** ile oluşturun.

| Hedef | Seçilecek alanlar | Sonuç |
| --- | --- | --- |
| **KiCad kütüphaneleri** | Şematik ve footprint için ayrı hedefler seçin. Yalnızca seçtiğiniz dosya türlerinin hedefi gerekir. | Birlikte alınan sembol ve footprint birbirine bağlanır. STEP dosyaları çalışma alanındaki `models/` klasörüne kopyalanır. Yalnızca STEP de alınabilir. |
| **Database Lib** | Kataloğu ve kategoriyi belirleyin. Şematik seçimi zorunludur. | Parça ve seçilen kaynaklar ilgili katalogda saklanır. Mevcut kayıt güncellenirse IPN ve kategori korunur. |

![JLC2KiCadLib aktarım ekranında örnek direnç için üç önizleme ve bağımsız şematik ve footprint hedefleri](docs/images/jlc-aktarim.png)

*Bu önizlemede yerel örnek dosyalar kullanılmıştır. Gerçek çizimler ve STEP bulunabilirliği seçtiğiniz ürüne bağlıdır.*

5. **Seçilenleri aktar** ile dosyaları hedefe yazın. **Mevcut kaydı değiştir** uyarısında listelenen değişiklikleri kontrol edin. **Evet** günceller, **Hayır** o aktarımı iptal eder. Aynı adlı footprint başka bir LCSC koduna aitse uygulama yeni dosyanın adına LCSC kodunu ekleyerek mevcut dosyayı korur.
6. **Geri** ile forma dönün. **KiCad** sekmesindeki sembol ve footprint referanslarını ve 3B model yolunu kontrol edin. Örneğin yalnızca footprint aldıysanız açık sembolün yeni bağlantısını kalıcı hale getirmek için **Kaydet** düğmesine basın. Başka bir Database Lib’e aktarım yaptıysanız kaydı hedef katalogdan açın. Açık formdaki farklı bir kaydın üzerine yazılmaz.

STEP sağlanmıyorsa şematik ve footprint’i yine alabilirsiniz. Önizleme oluşturulamazsa geçerli dosyaların aktarımı mümkün olabilir. Üretimden önce sembol pinlerini, pad numaralarını, ölçüleri ve model yönünü üreticinin teknik çizimiyle karşılaştırın.

<a id="projeden-aktar"></a>

## Projeden kütüphaneye parça aktarma

Daha önce kullandığınız bir konnektörü veya karttaki bir grup parçayı yeni kütüphanenize almak için **Projeden Aktar** ekranını kullanın. Uygulama kaynak projeyi okuyarak seçtiğiniz hedeflere yazar.

1. **Proje seç** ile yerel bir `.kicad_pro`, `.kicad_sch` veya `.kicad_pcb` dosyası açın. Uygulama aynı adlı şema ve PCB dosyalarını ve şemanın alt sayfalarını tarar. Elinizde yalnızca PCB varsa sembol çizimini alabilmek için kaynak sembol kütüphanesine de erişmeniz gerekebilir.
2. **Aktarım türü** menüsünden ihtiyacınızı seçin.

| Aktarım türü | Hedef ve sonuç |
| --- | --- |
| **Şematik + footprint** | Bir şematik ve bir footprint kütüphanesi seçin. Uygulama sembolü hedefteki footprint’e bağlar. |
| **Sadece şematik** | Yalnızca sembol çizimini şematik kütüphanesine alın. İlişkili footprint’in erişilebilirliğini ayrıca kontrol edin. |
| **Sadece footprint** | Fiziksel çizimi bir `.pretty` kütüphanesine alın. |
| **Veritabanı kataloğu** | Hedef kataloğu seçin ve kategoriyi seçin veya yazın. |

3. Hedefleri belirleyin. Gerekirse satırın sağındaki **+ Yeni kütüphane** düğmesini kullanın. **Şema**, **FP kaynağı** ve **3B** sütunlarından hangi verilerin bulunduğunu kontrol edin.
4. Referans, değer, MPN veya çizim adıyla arayın. **Ctrl** veya **Shift** ile birden fazla satır seçin. Filtrelenen listenin tamamı için **Görünenleri seç** ya da **Ctrl+A** kullanın.
5. **Seçilenleri aktar** düğmesine basıp hedefleri onaylayın. **Sonuç** sütununu kontrol edin. Atlanan satırı seçtiğinizde ayrıntısı ekranın altında görünür.

![Projeden Aktar ekranında Kart.kicad_sch dosyasındaki R1, R2 ve R3 için ayrı şematik ve footprint hedefleri](docs/images/projeden-aktar.png)

Bu işlem mevcut kayıtları korur. PCB üzerindeki çizim çıkarılamadığında uygulama erişebildiği kütüphane çizimini kullanabilir. Kart üzerinde değişiklik yaptıysanız **FP kaynağı** sütununu ve aktarım sonucunu özellikle kontrol edin. Bu sürüm yerel proje dosyalarını açar. GitHub bağlantısından doğrudan parça alma henüz desteklenmez.

<a id="elle-ekleme"></a>

## Elle parça ekleme ve düzenleme

**Katalog → Parça ekle** yeni bir taslak açar. Kayıtlı parçayı değiştirmek için satırı seçip **Düzenle** düğmesine basın. Formun solunda parçalar, sağında üç sekme bulunur.

### Parça sekmesi

Parça adını teknik değerden ve sipariş kodundan ayrı tutun. Ekran görüntüsündeki direnç için örnek kayıt şöyledir.

| Alan | Örnek | Ne için kullanılır? |
| --- | --- | --- |
| Parça adı | `100K %1 0805` | Listede görmek ve aramak istediğiniz ad. JLC’den gelen adı değiştirebilirsiniz. |
| Değer | `100k` | Şemada kullanılan elektriksel değer. Muadil taraması bu değeri okur. |
| Üretici parça no (MPN) | `DEMO-R0805-100K` | Üreticinin belirli ürüne verdiği numara. Gerçek kayıtta üretici verisini kullanın. |
| Parça kodu | `R-0805-001` | Varsa kurumunuzun kullandığı parça kodu. |
| Referans öneki | `R` | Şematik sembolün `R1`, `R2` gibi numaralandırılmasında kullanılan önek. |
| Ek özellikler | `Tolerans` → `±1 %`, `Güç` → `125 mW` | Kendi tanımladığınız, aranabilir ad ve değer çiftleri. |

![Parça düzenleme ekranında ad, değer ve üretici numarası ile elle eklenen tolerans ve güç özellikleri](docs/images/parca-duzenle.png)

- **+ Özellik ekle** ile satır açın, özellik adını ve değerini girin. **Sil** satırı taslaktan kaldırır. **Kaydet** ile özellikler sembolün özel alanlarına veya veritabanı kaydının teknik verilerine yazılır.
- **Şematik** kütüphanesinde parça adını değiştirmek sembolü yeniden adlandırır. Aynı kütüphanedeki birimler, türetilmiş semboller ve alternatif bağlantıları güncellenir. Eski adı kullanan harici projeleri ayrıca kontrol edin. Kayıtlı footprint’in dosya adı bu formda değiştirilemez.
- **Database Lib** kaydında kategori, değer ve sembol gerekir. Kategori seçmeden başlarsanız varsayılan kategori **Genel** olur. Yeni kayda bir IPN atanır. Görünen adı değiştirmek IPN’yi değiştirmez. Kategoriye bağlı **Teknik alanlar** varsa sayısal değerleri etikette belirtilen birimde girin.

### KiCad sekmesi

1. **KiCad sembolü → Seç** ile örneğin `Device:R` sembolünü bulun.
2. **KiCad footprint → Seç** ile örneğin `Resistor_SMD:R_0805_2012Metric` çizimini seçin. Her iki alan da `Kütüphane:Parça` biçiminde bir KiCad referansı kullanır.
3. **3B model** alanını kontrol edin. Gerekirse **Gözat** ile model dosyası seçin. Yerel footprint düzenleyicisinde **Model ekle** ile birden fazla model bağlayabilirsiniz.
4. Parça bilgilerini kontrol edip **Kaydet** düğmesine basın. Yerel şematik veya footprint kütüphanesinde **Seç** ile kaydın kendi çizimini değiştirdiğinizde uygulama onay ister. Database Lib’de referansları kaydetmeden önce kontrol edin.

Seçim ekranı ana pencere içinde açılır. **Global** sekmesinde kurulu KiCad kütüphaneleri ve global tablodaki etkin kütüphaneler, **Yerel** sekmesinde çalışma alanındaki kütüphaneler ve katalog çizimleri bulunur. Yerel seçim için global kayıt gerekmez. Arama tüm listeyi kapsar. **Tüm kütüphaneler** listesinden tek bir kaynak seçebilir, **Yenile** ile tekrar tarayabilirsiniz. Çift tıklama veya **Seç** sonucu forma taşır. **Geri** mevcut seçimi korur.

**Elinizde dosya varsa** hedef şematik veya footprint kütüphanesini açın. Formun üstündeki **Parça içe aktar** ile `.kicad_sym` dosyasından tek bir sembol seçin veya `.kicad_mod` dosyasını alın. Sembol çizimlerini, pinleri veya pad geometrisini değiştirmek için KiCad’in ilgili editörünü kullanın.

### Tedarikçiler sekmesi

LCSC, Mouser ve DigiKey kodlarını ayrı alanlara yazın. Bir alanın yanındaki **Ara** düğmesiyle ürünü sorgulayıp **Ürün bilgilerini forma aktar** komutunu kullanabilirsiniz. **Kaydet** ile değişikliği tamamlayın. Aynı parçaya ait diğer sipariş kodlarını ilgili tedarikçiden doğrulayarak ekleyin.

Formun altındaki **Yeni parça** düğmesi boş taslak açar. **Parça işlemleri → Taslak kopyala** benzer bir kaydı başlangıç olarak kullanmanızı sağlar. Kopyayı kaydetmeden önce ürün kodlarını, değeri ve çizim bağlantılarını kontrol edin.

<a id="tedarikci"></a>

## Tedarikçi arama ve API ayarları

Ürün kodunu henüz bilmiyorsanız **Tedarikçi Arama** ekranında MPN, tedarikçi kodu veya açıklama girin. Tek bir kaynak ya da **Tümü** seçeneğiyle **Ara** düğmesine basın.

| Kaynak | API Ayarları | Ortam değişkeni |
| --- | --- | --- |
| LCSC (JLCSearch) | Anahtar gerekmez. | — |
| Mouser | Search API Key | `MOUSER_API_KEY` |
| DigiKey | Client ID ve Client Secret | `DIGIKEY_CLIENT_ID` ve `DIGIKEY_CLIENT_SECRET` |

**API Ayarları → Ayarları kaydet** ile girilen bilgiler Windows kullanıcı hesabınıza bağlı olarak şifrelenir. Boş bırakılan alanlar için ortam değişkenleri kullanılır. Anahtarlarınızı kütüphane dosyalarına veya depoya eklemeyin.

Bir sonuç seçtikten sonra aşağıdaki işlemleri yapabilirsiniz.

- **Parça formuna aktar** ile hedef kütüphaneyi seçin. Tedarikçi kodu veya MPN ile tek bir eşleşme bulunursa mevcut kayıt açılır. Eşleşme yoksa yeni taslak hazırlanır. MPN ve seçilen kod aktarılır, üretici ve açıklama gibi boş alanlar mevcut bilgilerle doldurulur. Sonucu kontrol edip **Kaydet** düğmesine basın.
- **Footprint öner** ürünün kılıf bilgisine göre kurulu KiCad kütüphanelerinde aday arar. Pin sırasını ve ölçüleri veri sayfasıyla karşılaştırın.
- **Tedarikçi kodunu kopyala** ile sipariş kodunu panoya alın. LCSC sonucunda **JLC dosyalarını getir** düğmesi [çizim ve model aktarımını](#jlc) açar.

<a id="hizalama"></a>

## 3B modeli padlere hizalama

Model bir tarafa kaymışsa önce footprint’in doğru kılıfa ait olduğunu doğrulayın. Ardından aşağıdaki yollardan uygun olanı kullanın.

| Nerede çalışıyorsunuz? | Düzenleyiciyi açma | Kalıcı olarak kaydetme |
| --- | --- | --- |
| JLC aktarım önizlemesi | **3B model → Hizala** | **Uygula** ile dönün. **Footprint** ve **3B model** birlikte seçiliyken **Seçilenleri aktar** düğmesine basın. |
| Kayıtlı yerel footprint | **Kütüphaneler → Footprint** altında kütüphaneyi açın. Parçayı seçin, **Düzenle → KiCad → 3B hizala** yolunu izleyin. | Önce model bağlantısını kaydedin. Hizalamadan sonra **Uygula → Kaydet** ile işlemi bitirin. |

![3B hizalama ekranında üstten görünen 0805 direnç, X Y Z konumu ve derece cinsinden dönüş ayarları](docs/images/model-hizalama.png)

1. **Üstten** görünümde X ve Y konumlarını milimetre cinsinden değiştirerek terminalleri padlerin üzerine getirin. Model yan duruyorsa **Z −90°** veya **Z +90°** ile döndürün.
2. **Önden** görünümde Z yüksekliğini, **Açılı** görünümde genel yerleşimi kontrol edin. **Adım** değeri artı ve eksi düğmelerinin uyguladığı değişimi belirler.
3. Gerekirse **İlk değerlere dön** ile başlangıç ayarlarını geri alın. **X ve Y’yi sıfırla** yalnızca model ve footprint aynı başlangıç noktasını kullandığında doğru hizalamayı verir.

Konum ve dönüş, footprint’in `.kicad_mod` dosyasındaki ilk modele uygulanır. STEP dosyası, padler, ölçek ve diğer modeller korunur. **Aynı footprint’i kullanan parçalar bu hizalamayı paylaşır.**

<a id="arama"></a>

## Katalogda arama, favoriler ve muadiller

**Katalog** veya **Tüm Parçalar** ekranında parça adı, değer, IPN, MPN, tedarikçi kodu, açıklama ya da ek özelliklerle arama yapın. Birden fazla sözcük girdiğinizde sonuçlar hepsini karşılar. Örneğin `100K 0805` aramasıyla başlayıp üretici veya kütüphane filtresiyle listeyi daraltabilirsiniz.

- **Genel** seçilen parçanın 3B modelini, sembolünü, footprint’ini ve ürün bilgilerini gösterir. Tedarikçi satırındaki **Ara ↗** ilgili ürün için arama başlatır.
- **Kaynaklar** açıklamayı, kategoriyi, değeri ve kayıtlı dosya bağlantılarını gösterir. **Kaynak eksik** filtresi sembol, footprint veya model alanlarından en az biri boş olanları bulur. **Tanımlı** etiketi alanların dolu olduğunu gösterir. Dosya kontrolü için [Kütüphane kontrolü](#sorun-giderme) komutunu kullanın.
- **Alternatifler → Aday ara → Alternatif olarak ekle** aynı kütüphanedeki iki parça arasında karşılıklı bağlantı kaydeder. **Bağlantıyı kaldır** ile ilişkiyi silebilirsiniz.

**Muadil bul** Katalog’da etkin kütüphaneyi, Tüm Parçalar’da birden fazla kaynağı tarar. Direnç ve kondansatör olarak tanınan kategorilerde nominal değeri ve footprint referansı aynı olan adayları arar. Kayıtlı teknik verilere göre tolerans, gerilim, güç, sıcaklık katsayısı veya dielektrik bilgilerini karşılaştırır. Eksik veriler **Kontrol gerekli** olarak belirtilir. Otomatik taramayı kullanmak için `Dirençler` ve `Kondansatörler` gibi ayrı kategori veya şematik kütüphanesi adları seçin. Ekran görüntüsündeki karma `Pasifler` adı parça türünü belirtmez.

Öneriler kendiliğinden alternatif olarak kaydedilmez. Üretici veri sayfasını ve devrenizin çalışma koşullarını kontrol ettikten sonra uygun adayı bağlayın. Boş listede **Muadil demosunu dene** ile örnek karşılaştırmayı açabilirsiniz.

### Kısayollar

| İşlem | Sonuç |
| --- | --- |
| **Ctrl+K** | Tüm Parçalar’a geçer, filtreleri sıfırlar ve arama metnini seçer. |
| **Ctrl+tıklama** / **Shift+tıklama** | Tek tek satır veya aralık seçer. |
| **Ctrl+A** | Liste odaktayken görünen satırları seçer. |
| **Ctrl+C** | Seçimi IPN, MPN, değer ve footprint sütunlarıyla tabloya yapıştırılabilir biçimde kopyalar. |
| **Sağ tıklama** | IPN, MPN veya footprint gibi alanları ayrı ayrı kopyalama seçeneklerini açar. |
| **Yıldız** / **Ctrl+D** | Yıldız tek kaydın durumunu değiştirir. Ctrl+D seçimi favorilere ekler, tamamı favoriyse çıkarır. **Favoriler** düğmesi listeyi süzer. |
| **Önizlemeye çift tıklama** / **Esc** | Büyük önizlemeyi açar veya kapatır. **Ctrl + fare tekerleği** yakınlaştırır, sürükleme görünümü kaydırır. **Sığdır** çizimin tamamını gösterir. |

Favoriler bu bilgisayarda kullanıcıya özel tutulur. Kütüphane yolu ve parça koduyla eşleştikleri için kütüphaneyi taşıdıktan sonra favorileri yeniden seçmeniz gerekebilir.

<a id="kicad"></a>

## Kütüphaneleri KiCad’e bağlama

### Tüm projelerde kullanmak için global kayıt

**Kütüphaneler** ekranında her satırın yanında bağlantı durumunu gösteren bir nokta bulunur.

| Gösterge | Anlamı ve yapılacak işlem |
| --- | --- |
| 🟢 Yeşil | Kütüphane KiCad’in diskteki global tablolarında etkin. Model dosyalarının veya ODBC bağlantısının çalıştığını ayrıca kontrol edin. |
| 🔴 Kırmızı | Etkin global kayıt bulunamadı. Bağlamak için noktaya tıklayın. |

**KiCad kapalıysa** pano kutusunu boş bırakın. Kırmızı noktaya tıklayın veya **KiCad bağlantıları → Bu PC'ye global bağla** komutunu kullanın. Uygulama tablo dosyalarını günceller. **Yenile** ile diskteki durumu kontrol edin. Bağımsız şematik ve footprint kütüphanelerini kullanıyorsanız ikisinin de bağlantısını kontrol edin.

### KiCad açıkken yeniden başlatmadan ekleme

1. **KiCad açık · panoya kopyala** kutusunu işaretleyin. Global kayıt için renkli noktayı, proje kaydı için **Projeye kopyala…** düğmesini kullanın. Uygulama ilk kayıt grubunu panoya alır ve tablo dosyalarını doğrudan değiştirmez.
2. KiCad’de ilgili editörde **Preferences → Manage Symbol Libraries** veya **Preferences → Manage Footprint Libraries** penceresini açın.
3. Uygulamanın belirttiği **Global** ya da **Project Specific** sekmesine geçin. Hücre düzenleme moduna girmeden tabloya bir kez tıklayın. **Ctrl+V** ile yapıştırın, satırları kontrol edin ve **OK** ile kaydedin.
4. İkinci tablo gerekiyorsa **Kayıtları kopyala** ile o tabloya ait satırları da yapıştırın. Uygulamada **Bitti** ve ardından **Yenile** düğmelerini kullanın.

Yeşil noktayla gösterilen bir şematik veya footprint kaydı açık editörde henüz görünmüyorsa pano modunda yeşil noktaya tıklayarak satırı tekrar alabilirsiniz. Zaten görünen kaydı ikinci kez yapıştırmayın.

<a id="projeye-kopyala"></a>

### Tek bir projeyle taşımak için projeye kopyalama

**Projeden Aktar** tasarımdan kütüphaneye parça alır. **Projeye kopyala…** seçili kütüphanenin bağımsız bir kopyasını tasarımın yanına koyar.

1. **Kütüphaneler** ekranında bir şematik veya footprint kütüphanesi seçin. KiCad açıksa önce pano modunu işaretleyin.
2. **Projeye kopyala…** düğmesine basıp hedef `.kicad_pro` dosyasını seçin.
3. Uygulama seçili kütüphaneyi, çalışma alanında bulduğu bağlı çizimleri ve kullanılan yerel modelleri projenin `KiCad_Libs/` klasörüne kopyalar. Bildirilen harici bağımlılıkları kontrol edin. Pano modundaysanız yukarıdaki **Project Specific** adımını tamamlayın.

Proje tablolarında `${KIPRJMOD}/KiCad_Libs/footprints/Pasif_SMD.pretty` gibi proje klasörüne göre çözülen yollar kullanılır. Projeyi taşırken `KiCad_Libs/` klasörünü ve oluşan `sym-lib-table` ile `fp-lib-table` dosyalarını birlikte taşıyın.

Proje kopyası, ortak kütüphanedeki sonraki değişiklikleri otomatik almaz. Hedefte aynı yolda farklı içerik varsa uygulama üzerine yazmadan durur. Projeye özel kayıtlar global noktanın rengini değiştirmez. Database Lib, bilgisayardaki yerel ODBC bağlantısını kullanır.

<a id="bom"></a>

## Tedarikçi kodlarını BOM’a ekleme

KiCad, malzeme listesini şemaya yerleştirilmiş sembollerin alanlarından üretir. Şematik kütüphanesine veya Database Lib’e kaydettiğiniz **MPN**, **LCSC**, **Mouser** ve **DigiKey** alanlarını BOM’a ayrı sütunlar olarak ekleyebilirsiniz. Yalnızca footprint kaydına yazılmış bir kod şemadaki sembole kendiliğinden geçmez.

1. Parçanın **Tedarikçiler** sekmesindeki kodları kaydedin. Üretici numarasını **Parça → Üretici parça no (MPN)** alanında tutun.
2. Parça şemaya daha önce yerleştirildiyse KiCad Şematik Editörü’nde **Tools → Update Symbols from Library…** komutunu açın. Güncellenecek parçaları ve alanları seçin. Alan içeriklerini yenilemek için **Update/reset field text** seçeneğini kontrol edin. Projeye özgü değerleri korumak için yalnızca gerekli alanları güncelleyin.
3. **Tools → Generate Bill of Materials… → Edit** sekmesinde `MPN`, `LCSC`, `Mouser` ve `DigiKey` sütunlarını görünür yapın. Varsayılan çıktı bu sütunları içermeyebilir.
4. Aynı değer ve footprint’e sahip farklı ürünlerin tek satırda birleşmesini önlemek için gruplamaya MPN’yi de ekleyin. Düzeni sonraki kullanımlar için bir **Preset** olarak kaydedin.
5. **Export** sekmesinde dosya biçimini ve konumunu seçin. **Export** düğmesine basıp çıkan dosyayı kontrol edin.

Örneğin iki aynı direnç, MPN’ye göre de gruplandığında aşağıdaki gibi bir satır oluşturabilir. Boş hücreler o tedarikçi için kod kaydedilmediğini gösterir.

| Refs | Value | Footprint | Qty | MPN | LCSC | Mouser | DigiKey |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| R1, R2 | 100k | Pasif_SMD:R_0805_2012Metric | 2 | DEMO-R0805-100K | DEMO-LCSC | | DEMO-DK |

Ayrıntılar için [KiCad 10 Şematik Editörü kılavuzundaki](https://docs.kicad.org/10.0/en/eeschema/eeschema.html) **Generating a bill of materials** bölümüne bakabilirsiniz.

<a id="tasima"></a>

## Dosyalar, yedekleme ve paylaşım

Yeni çalışma alanında `.kpm_workspace` işaret dosyası ve dört klasör oluşturulur. **Kütüphaneler → İşlemler → Dosya konumlarını göster** ile seçiminizin tam yollarını görebilirsiniz.

| Konum | İçerik |
| --- | --- |
| `symbols/` | Bağımsız şematik kütüphaneleri, örneğin `Pasifler.kicad_sym`. |
| `footprints/` | Footprint kütüphaneleri, örneğin `Pasif_SMD.pretty/` ve içindeki `.kicad_mod` dosyaları. |
| `models/` | Çalışma alanına alınan yerel 3B modeller. |
| `catalogs/default/` | İlk katalog oluşturulduğunda `parts.sqlite`, `ParcaKatalogu.kicad_dbl` ve kataloğa ait `symbols/`, `footprints/`, `models/` klasörleri. |
| `catalogs/<kimlik>/` | Sonradan oluşturduğunuz diğer kataloglar. |
| `kataloglar.local.json` | Katalogların görünen adları ve etkin katalog seçimi. |

Mevcut bir kütüphaneyi eklemek için `.kicad_sym` dosyasını `symbols/` içine, `.pretty` klasörünü içeriğiyle birlikte `footprints/` içine kopyalayın. Uygulamayı kapatıp aynı çalışma alanını yeniden açın ve model yollarını kontrol edin. Eski `KiCad_Kutuphane/` düzenindeki kataloglar da yerinde açılabilir.

- **Tam yedek** için uygulamayı kapatıp çalışma alanının tamamını kopyalayın. İşlem sırasında oluşturulan otomatik yedekler belirli dosyaları kapsar.
- **Tek kütüphane paylaşmak** için **Kütüphaneler → İşlemler → Taşınabilir ZIP oluştur** komutunu kullanın. Şematik veya footprint paketine bulunabilen yerel bağımlılıklar eklenir. Pakette `KURULUM.txt` varsa harici bağımlılıkları kontrol edin. Yerel modeller paketlendiyse alıcı bilgisayarda KiCad’in **Yolları Yapılandır** ekranında `KPM_LIBRARY_ROOT` değişkenini ZIP’in çıkarıldığı klasöre ayarlayın.
- **Katalog paylaşmak** için aynı ZIP komutunu katalog satırında kullanın. Paket başlatıcıyı, uygulama modüllerini ve katalog dosyalarını içerir. Hedef bilgisayarda paketi çıkarın, ODBC sürücüsünü kontrol edin ve KiCad global bağlantısını yeniden kurun.
- **Kullanılmayan kataloğu arşivlemek** için önce başka bir kütüphaneyi etkinleştirin. **Arşivle** ile katalog kayıtlarını salt okunur hale getirin. Tekrar düzenlemek için **Arşivden çıkar** seçeneğini kullanın.

<a id="sorun-giderme"></a>

## Sık karşılaşılan sorunlar

| Belirti | İlk kontrol |
| --- | --- |
| Katalog boş veya Parça ekle görünmüyor. | **Kütüphaneler** ekranında bir kütüphaneyi çift tıklayarak açın. Arama ve favori filtrelerini temizleyin. |
| Kendi çizimimi seçim ekranında bulamıyorum. | **Yerel** sekmesine geçin, kütüphane filtresini kaldırın ve **Yenile** düğmesine basın. |
| Tanımlı yazıyor ama önizleme yok. | **Kaynaklar** sekmesindeki ad ve yolları kontrol edin. **Kütüphaneler → İşlemler → Kütüphane kontrolü** ile ilgili kaynağı tarayın. 2B için Inkscape ve `kicad-cli`, 3B için footprint bağlantısı, model dosyası ve KiCad Python kurulumuna bakın. |
| JLC aktarımında 3B model seçilemiyor. | Ürün için geçerli STEP bulunmayabilir. Diğer dosyaları alıp modeli sonradan **KiCad → Gözat** ile ekleyin. Çok birimli sembollerde ve birden çok STEP bulunan aktarımlarda ilk birim veya model önizlenir. |
| Parça KiCad’de görünmüyor. | Şematik ve footprint bağlantılarını ayrı ayrı kontrol edin. Açık editör için pano yöntemini kullanın. Database Lib için ODBC sürücüsünü ve taşınmış katalogların yollarını doğrulayın. |
| Eski bir sembol dosyasını düzenleyemiyorum. | Yedek aldıktan sonra kütüphaneyi KiCad 10 Sembol Editörü’nde açıp güncel biçimde kaydedin. |
| BOM’da kod sütunu eksik veya boş. | [BOM ayarlarında](#bom) sütunu görünür yapın ve şemadaki sembolün ilgili alanında kodun bulunduğunu doğrulayın. |

## Sürüm kapsamı ve geliştirme

Bu kılavuz Windows masaüstü uygulamasının **2.9.0 Beta 2** sürümünü anlatır. Önceki sürümlerdeki GitHub eşitleme, proje onarma ve revizyon karşılaştırma ekranları bu pakette bulunmaz.

Giriş noktası [KiCad_Manager.pyw](KiCad_Manager.pyw), uygulama kodu [kicad_manager/](kicad_manager/), otomatik testler [tests/](tests/) altındadır. Testleri depo kökünden çalıştırabilirsiniz.

```powershell
python -B -m unittest discover
```

[Lisans — GNU AGPL v3](LICENSE)
