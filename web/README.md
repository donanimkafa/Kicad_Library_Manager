# KiCad Manager • Katalog prototipi

Katalog.html dosyasını Chrome veya Edge ile açın. Bu bağımsız önizleme React ve stilleri içerir. Katalog.png gerçek tarayıcı görüntüsüdür.

16 örnek kayıtla başlar. Ctrl+K aramayı açar. Modeli yatay sürükleyerek döndürebilirsiniz. Model ve çizimler temsili SVG görselleridir. Diğer menüler kapsam dışıdır. Masaüstü uygulamasıyla, KiCad ile veya sunucuyla bağlantı kurulmaz.

JSON içe aktarma bir nesne dizisi kabul eder. Örnek formda hazır gelir. Alanlar id, name, maker, category, pkg ve status (Tam veya 3D eksik). Deneme verileri bu tarayıcının localStorage alanında kicad-demo-v1 anahtarıyla tutulur. Dosya konumu değişirse veya farklı bir tarayıcı kullanırsanız kayıtlar görünmeyebilir.

## Geliştirme

Node.js 22.12+ ve npm ile bu dizinde çalıştırın.

```sh
npm install
npm run dev
```

Kaynak giriş noktası main.tsx, stiller style.css, örnek veri catalog.ts, görseller Preview.tsx içindedir. npm run build tip denetimini ve Vite derlemesini çalıştırır. dist dizinindeki çıktıyı npm run preview ile inceleyebilirsiniz. Katalog.html bağımsız bir anlık kopyadır ve Vite tarafından güncellenmez. Üçüncü taraf lisansları NOTICES.txt içindedir.
