"""KiCad Manager — projects ui."""

from contextlib import closing
from copy import copy
from pathlib import Path
from tkinter import filedialog as fd
from tkinter import messagebox as mb
from tkinter import ttk
import os
import queue
import threading
import tkinter as tk
import traceback
import webbrowser

from .catalog_data import registry_snapshot
from .catalog_import import import_rows, plan_rows
from .common import norm
from .compare_ui import Compare, GlobalBrowser
from .global_index import global_3d, global_state
from .list_filters import RowFilter
from .matching import MatchSession
from .matching_history import history
from .project_files import SheetChoice
from .project_migration import inventory, migrate
from .repair_ui import App
from .transfer_ui import ReviewDialog, TransferDialog
from .widgets import action_menu, bar, button, gridview, noteview


GUIDE="""KiCad Library & Project Manager   /   V2.9.0 Beta 1

1. Kütüphaneler sekmesinden hedef kataloğu seçin. Projeler ve Eşleştirme sekmesindeki veritabanı yolunu kontrol edin. Stable ve V2 ile aynı kataloğa eş zamanlı yazmayın.

Global kütüphaneler
Katalog sütunu yalnız aktif veritabanındaki IPN adaylarını gösterir. Global sütunlar KiCad 10'un etkin yerel sembol ve footprint kütüphanelerini gösterir. Projeye özel tablolar global sayılmaz. Eksik yollar Tarama notları bölümündedir.
Program bütün global isimler içinde aynı parçanın adını arar. Pin/pad ve çizim karşılaştırmasını geçen tek uygun aday veya doğru özgün bağlantı yeni kayıt için seçilir. Ad yok, farklı isimli bir eşdeğer bulunmadığını garanti etmez. Global kütüphaneler düğmesiyle farklı isimleri arayabilir, çizimleri karşılaştırabilir ve seçimi değiştirebilirsiniz.
Geometriyle tara farklı isimlere sahip çizimleri de karşılaştırır. Sonuçlar otomatik seçilmez. Var • seçili, yeniden kullanılabilecek çizimin kaynağını gösterir. Mevcut IPN kayıtları değişmez. Yerel seçimi çizimi kataloğa alır. Başka bir bilgisayarda merkez katalog için Kütüphaneler > KiCad bağlantıları > Bu PC’ye global bağla seçeneğini çalıştırın. Global 3D sütunu footprint model bağlantılarını ve dosya adaylarını gösterir. Dosya adı mekanik uygunluk garantisi vermez. Model konumunu ayrıca inceleyin.

2. Proje tara ile .kicad_pro dosyasını seçin. Aynı adlı şema yoksa program alt dizinlerde de proje kök kimliğini arar. Kesin eşleşme yoksa ana .kicad_sch dosyasını elle seçin. PCB, proje dosyasının adıyla aranır. Okunan dosyaları Tarama notları bölümünde görebilirsiniz. Kopyada dosya adları korunur. Güç sembolleri, BOM dışı parçalar ve yalnız PCB'de bulunan mekanik öğeler ticari listeye alınmaz. Bunlar için yerel onarım kullanılabilir.

3. Bir satıra çift tıklayın. Katalog adaylarını, eşleşme nedenlerini, pinleri, padleri ve modelleri inceleyin. Güçlü adaylar dahi siz onaylayana kadar projeye uygulanmaz. Yalnızca değer veya paket benzerliği ticari eşitliği kanıtlamaz. Çizim farkları otomatik bağlantıyı engeller. Alternatif parçalar ayrı kalır.

4. Tek parça için satıra sağ tıklayıp Veritabanına aktar seçeneğini kullanın. Toplu aktarım için sol sütundaki kutuları işaretleyip İşaretlenenleri aktar düğmesine basın. Kategori ve Footprint filtreleri birlikte çalışır. Başlıktaki kutu görünür satırları işaretler. Filtre dışında kalan işaretler korunur ve aktarım, yalnız görünen işaretleri kapsar. Kategori seçin veya yeni ad yazın. Aktarımı incele, kullanılacak ve oluşturulacak kaynakları gösterir. Kırık bağlantı onarımları ve farklı çizim varyantları satır bazında onay ister. Bilgileri düzenle ile önce üretici, MPN veya diğer alanları değiştirebilirsiniz. Eksik alanı veya mükerrer kodu olan gruplar sonuçta listelenir.

5. Proje kopyası oluştur yalnızca onaylı grupları veritabanına bağlar. Hibrit açıkken diğer kurtarılabilir parçaları proje içindeki ProjectLocal kütüphanesine alır. Kapalıyken diğer bağlantıları korur. Kaynak klasörün içeriği kopyalandığından projeye özel bir klasör kullanın. KiCad'i kapatıp kaydedin. Dosya kilitleri, yedekler ve Git geçmişi kopyalanmaz.

6. Kopyadaki HTML raporunu ve önce/sonra ERC, DRC sonuçlarını inceleyin. Net bağlantıları veya değerleri değişirse çıktı verilmez. Artan bulgular varsa kopya CHECK etiketi alır. Bağlanan projeler merkezi katalog ve SQLite3 ODBC sürücüsüne ihtiyaç duyar. Yerel onarım ise önceki bağımsız kurtarma aracını açar.

7. Nerede kullanılıyor ekranı bu bilgisayarda taranan projeleri listeler. Klasör tara ile birden fazla projeyi dizine ekleyin. Önceki onaylar aynı katalog ve parça imzasında öneri olur. Güncellik için yeniden tarayın. GitHub sekmesinden paylaşımı kendiniz başlatın.

Karşılaştırma penceresinde Sembol, Footprint veya 3D Model seçip Bu alanı katalogdan al düğmesine basın. Uyumlu sembol ve footprint seçimi yeni kayıt aktarımında kullanılır. Elle seçilen 3D dosya onaylı proje kopyasında ilk model yoluna uygulanır. Mevcut dönüş ve konum korunur. Model yoksa varsayılan yerleşimle eklenir.

Önizlemeler taslak niteliğindedir. Çok birimli semboller üst üste görünebilir. 3D için erişilebilir bir model ve KiCad 10 gerekir."""


class ProjectsTab(ttk.Frame):
    def __init__(self,parent,db,dbl,registry,refresh,change_catalog):
        super().__init__(parent,padding=12);self.db=db;self.dbl=dbl;self.registry=registry;self.refreshcat=refresh; self.change_catalog=change_catalog
        self.S=None;self.busy=False;self.events=queue.Queue();self.sortcol=1;self.reverse=False;self.output=None
        self.marked = set()
        self.context_menu = tk.Menu(self, tearoff=False)
        style=ttk.Style();style.configure('KPM.Treeview',rowheight=30,font=('Segoe UI',10));style.configure('KPM.TButton',font=('Segoe UI',10,'bold'),padding=(7,5))
        self.title=tk.StringVar(value='Bir KiCad projesi seçin');self.stats=tk.StringVar();self.status=tk.StringVar(value='Proje tarama kataloğa veya projeye yazmaz.')
        self.query=tk.StringVar();self.mode=tk.StringVar(value='Tümü');self.hybrid=tk.BooleanVar(value=True)
        self.detailtext=tk.StringVar(value='Adayları yan yana görmek için bir satıra çift tıklayın.')
        top=bar(self);ttk.Label(top,textvariable=self.title,font=('Segoe UI',15,'bold'),foreground='#15566a').pack(side='left')
        button(top,'Yardım',lambda:noteview(self,'Kullanım',GUIDE),side='right');button(top,'Yerel onarım',self.localrepair,side='right');button(top,'Katalog klasörü değiştir',self.changebase,side='right')
        ttk.Label(self,text='Aktif veritabanı   '+str(db),foreground='#486270').pack(anchor='w')
        t = bar(self)
        button(t, 'Proje tara', self.choose, 'KPM.TButton')
        button(t, 'Klasör tara', self.batch)
        button(t, 'Proje geçmişi / Nerede kullanılıyor?', self.usage)
        self.scan_tools = action_menu(t, 'Tarama işlemleri', (
            ('Katalogla tekrar eşleştir', self.reload), ('Geometriyle tara', self.deep),
            ('Tarama notları', self.notes), ('CSV olarak kaydet', self.csv)))
        self.scan_tools.pack(side='left', padx=3)
        ttk.Label(self,textvariable=self.stats,font=('Segoe UI',10,'bold')).pack(anchor='w',pady=4)
        t=bar(self);ttk.Label(t,text='Ara   ').pack(side='left');ttk.Entry(t,textvariable=self.query,width=31).pack(side='left',ipady=3)
        ttk.Combobox(t,textvariable=self.mode,values=['Tümü','Katalog adayı yok','Güçlü','Aday','Çoklu aday','Fark var','İncele','Onaylı','3D eksik','Onaysız','Global sembol bağlı','Global footprint bağlı','Global sembol incele','Global footprint incele','Global 3D eksik'],state='readonly',width=23).pack(side='left',padx=6)
        self.global_button = button(t,'Global kütüphaneler',self.globals)
        self.strong_button = button(t,'Güçlü adayları onayla',self.strong)
        filters = bar(self)
        self.category_filter = RowFilter(filters, 'Kategori', 'Tüm kategoriler', 'Kategorisiz', 23, self.fill)
        self.footprint_filter = RowFilter(
            filters, 'Footprint', 'Tüm footprintler', 'Footprint atanmamış', 45, self.fill, qualified=True,
        )
        button(filters, 'Filtreleri temizle', self.clear_filters)
        self.progress=ttk.Progressbar(self,mode='indeterminate');self.progress.pack(side='bottom',fill='x',pady=3)
        ttk.Label(self,textvariable=self.status,wraplength=1100).pack(side='bottom',anchor='w')
        t=ttk.Frame(self);t.pack(side='bottom',fill='x',pady=4)
        ttk.Checkbutton(t,text='Hibrit • Eşleşmeyenleri yerel kütüphanede tut',variable=self.hybrid).pack(side='left')
        self.output_button = button(t,'Proje kopyası oluştur',self.output_project,'KPM.TButton','right')
        self.report_button = button(t,'Son rapor',self.report,side='right')
        for control in (self.scan_tools, self.global_button, self.strong_button, self.output_button, self.report_button):
            control.state(['disabled'])
        t=ttk.Frame(self);t.pack(side='bottom',fill='x',pady=4)
        self.transfer_button = button(t, 'İşaretlenenleri aktar', self.import_selected, 'KPM.TButton')
        self.clear_button = button(t, 'İşaretleri temizle', self.clear_marks)
        self.transfer_button.state(['disabled'])
        self.clear_button.state(['disabled'])
        self.mark_summary = tk.StringVar(self, 'Tek parça için satıra sağ tıkla.')
        ttk.Label(t, textvariable=self.mark_summary).pack(side='left', padx=8)
        ttk.Label(self,textvariable=self.detailtext,wraplength=1080,foreground='#254b61',justify='left').pack(side='bottom',anchor='w',pady=4)
        self.headers=['☐','Referans','Adet','Değer','Katalog','Global sembol','Global footprint','Global 3D','Proje 3D','MPN','Kategori','Aday / Onaylı IPN','Footprint','Eşleşme nedeni']
        self.tv=t=gridview(self,self.headers,[38,92,48,85,88,114,114,93,82,102,90,155,142,135],12)
        t.column(0, width=38, minwidth=38, stretch=False, anchor='center')
        t.heading(0, text='☐', command=self.toggle_visible_marks)
        for j,h in enumerate(self.headers[1:],1):t.heading(j,text=h,command=lambda j=j:self.sort(j))
        for state,color in [('Onaylı','#d9f3e7'),('Güçlü','#def0fb'),('Eksik','#fff0db'),('İncele','#ffe5e1'),('Fark var','#ffe9df'),('Çoklu aday','#f2eafa')]:t.tag_configure(state,background=color)
        t.bind('<<TreeviewSelect>>',lambda e:self.detail())
        t.bind('<Button-1>',self.check_click)
        t.bind('<Double-1>',self.row_double_click)
        t.bind('<Button-3>',self.row_menu)
        t.bind('<space>',self.check_key)
        t.bind('<Return>',lambda e:self.compare())
        self.query.trace_add('write',self.fill);self.mode.trace_add('write',self.fill)
        self.poll_timer = self.after(130, self.poll)
    def changebase(self):
        if self.busy:return
        p=fd.askdirectory(title='Stable programının bulunduğu klasör veya parts.sqlite klasörü',parent=self)
        if p:
            self.change_catalog(p)
    def destroy(self):
        if self.poll_timer is not None:
            self.after_cancel(self.poll_timer)
            self.poll_timer = None
        if self.S and not self.busy:self.S.close()
        super().destroy()
    def start(self,fn,done):
        if self.busy:return
        self.busy=True;self.progress.start(12)
        w=tk.Toplevel(self);w.title('KiCad • İşlem sürüyor');w.transient(self.winfo_toplevel());w.grab_set();w.protocol('WM_DELETE_WINDOW',lambda:None)
        ttk.Label(w,textvariable=self.status,padding=20,wraplength=500).pack();self.waitwin=w
        def worker():
            try:
                result=fn(lambda z:self.events.put(('msg',z)))
                self.events.put(('ok',(done,result)))
            except Exception as e:self.events.put(('err',str(e) or traceback.format_exc()))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        self.poll_timer = None
        try:
            while True:
                kind,obj=self.events.get_nowait()
                if kind=='msg':self.status.set(obj);continue
                self.busy=False;self.progress.stop();self.waitwin.destroy()
                if kind=='err':self.status.set('İşlem tamamlanamadı.');mb.showerror('İşlem tamamlanamadı',obj[:2400],parent=self)
                else:obj[0](obj[1])
        except queue.Empty:pass
        finally:
            if self.winfo_exists():
                self.poll_timer = self.after(120, self.poll)
    def choose(self):
        p=fd.askopenfilename(parent=self,title='Ana KiCad projesi',filetypes=[('KiCad projesi','*.kicad_pro *.kicad_sch')])
        if p:self.scan(p)
    def scan(self,p,sch=None,category_hint=None):
        if self.busy:return
        def load(log):
            try:return MatchSession(p,self.db,self.dbl,log,sch=sch)
            except SheetChoice as choice:return choice
        self.status.set('Şema, PCB ve katalog inceleniyor…')
        self.start(load, lambda session: self.loaded(session, category_hint))
    def loaded(self,S,category_hint=None):
        if isinstance(S,SheetChoice):
            self.status.set('Yeni proje açılmadı. Önceki seçim korunuyor.' if self.S else 'Ana şema seçilmedi.')
            if not mb.askyesno('Ana şema seçimi',str(S)+'\n\nBu proje için ana şemayı şimdi seçmek ister misiniz?',parent=self):return
            options=dict(parent=self,title='Alt sayfaları içeren ana şemayı seçin',initialdir=str(S.project.parent),
                         filetypes=[('KiCad şeması','*.kicad_sch')])
            if len(S.candidates)==1:
                options.update(initialdir=str(S.candidates[0].parent),initialfile=S.candidates[0].name)
            path=fd.askopenfilename(**options)
            if path:self.scan(S.project,path,category_hint)
            return
        if self.S:self.S.close()
        self.marked.clear()
        self.category_filter.select(None)
        self.footprint_filter.select(None)
        if category_hint:
            for row in S.rows:
                if not row.approved:
                    row.category = category_hint
        self.S=S;self.output=None;self.title.set(S.P.file.name);self.mode.set('Tümü');self.query.set('');self.fill()
        self.status.set('Ana şema • '+str(S.P.sch.relative_to(S.P.root))+'    /    PCB • '+
                        (S.P.pcb.name if S.P.pcb in S.P.docs else 'Bulunamadı, yalnız şema tarandı.')+'    /    Karşılaştırmak için satıra çift tıklayın.')
    def reload(self):
        if not self.S:return
        self.start(lambda log:self.S.reload(),lambda _:(self.fill(),self.status.set('Aktif katalog yeniden okundu.')))
    def selected(self):
        return [self.S.rows[int(i)] for i in self.tv.selection()] if self.S else []
    def single(self):
        rows=self.selected()
        if len(rows)!=1:mb.showinfo('Seçim','Bir satır seçin.',parent=self);return
        return rows[0]
    def sort(self,j):self.reverse=self.sortcol==j and not self.reverse;self.sortcol=j;self.fill()
    def row_category(self, row):
        ipn = row.approved or getattr(row, 'imported_ipn', '')
        return (self.S.snap.parts.get(ipn, {}).get('category') or row.category or '').strip()

    def clear_filters(self):
        self.category_filter.select(None)
        self.footprint_filter.select(None)
        self.query.set('')
        self.mode.set('Tümü')

    def filter_by_row(self, selector, value):
        selector.select(value)
        self.fill()

    def fill(self,*_):
        if not self.S:return
        S=self.S;t=self.tv;sel=t.selection();pos=t.yview()[0];t.delete(*t.get_children());rows=[]
        query=norm(self.query.get()).split();mode=self.mode.get()
        categories = [self.row_category(row) for row in S.rows]
        self.category_filter.refresh(categories)
        self.footprint_filter.refresh(row.fid for row in S.rows)
        self.marked = {item for item in self.marked if self.can_mark(item)}
        for j,r in enumerate(S.rows):
            category = categories[j]
            if not self.category_filter.accepts(category) or not self.footprint_filter.accepts(r.fid):
                continue
            model='Seçildi' if r.model_override else 'Yok' if not r.models else 'Eksik' if any(not p for _,p in r.models) else 'Mevcut'
            gs,gf=global_state(S,r,'sym'),global_state(S,r,'fp');gm=global_3d(r)
            filters={'Katalog adayı yok':not r.candidates,'3D eksik':model in ('Eksik','Yok'),'Onaysız':not r.approved,
                     'Global sembol bağlı':bool(r.links['sym']),'Global footprint bağlı':bool(r.links['fp']),
                     'Global sembol incele':not r.links['sym'],'Global footprint incele':not r.links['fp'],'Global 3D eksik':gm!='Var'}
            if mode not in ('Tümü',r.state) and not filters.get(mode):continue
            vals=[', '.join(r.refs),len(r.refs),r.data['resistance'],'Aday yok' if r.state=='Eksik' else r.state,gs,gf,gm,model,r.data['mpn'],category,r.approved or getattr(r,'imported_ipn','') or r.choice,r.fid.split(':')[-1],r.reason]
            vals.insert(0, self.mark_symbol(str(j)))
            hay=norm(' '.join(map(str,vals))+' '+r.sid+' '+r.fid+' '+' '.join(map(str,r.data.values())))
            if all(z in hay for z in query):rows.append((str(j),vals,r.state))
        rows.sort(key=lambda a:a[1][2] if self.sortcol==2 else norm(a[1][self.sortcol]),reverse=self.reverse)
        for i,vals,state in rows:t.insert('','end',iid=i,values=vals,tags=(state,))
        keep=[i for i in sel if t.exists(i)]
        if keep:t.selection_set(keep);t.yview_moveto(pos)
        elif rows:t.selection_set(rows[0][0])
        self.stats.set(f'{sum(len(r.refs) for r in S.rows)} yerleşim     /     {len(S.rows)} grup     /     {sum(not r.candidates for r in S.rows)} adaysız     /     {sum(bool(r.approved) for r in S.rows)} onaylı     /     {len(rows)} görünür')
        self.update_marks()
        self.detail()
        self.scan_tools.state(['!disabled'])
        self.report_button.state(['!disabled' if self.output else 'disabled'])
        self.output_button.state(['!disabled' if any(r.approved for r in S.rows) else 'disabled'])
        can_approve = any(S.rows[int(i)].strong and not S.rows[int(i)].approved for i, _, _ in rows)
        self.strong_button.state(['!disabled' if can_approve else 'disabled'])
    def detail(self):
        rows=self.selected()
        self.global_button.state(['!disabled' if len(rows) == 1 else 'disabled'])
        if not rows:
            message = 'Bu filtrelerle eşleşen parça yok.' if self.S and not self.tv.get_children() else 'Satır seçin.'
            self.detailtext.set(message)
            return
        r=rows[0];detail=' / '.join(sorted(r.issues)) or r.reason or 'Katalogda aday bulunamadı'
        self.detailtext.set(f"{', '.join(r.refs)[:70]}  •  {r.sid}  •  {r.fid}  •  {detail[:130]}")

    def can_mark(self, item):
        if not self.S or not item:
            return False
        row = self.S.rows[int(item)]
        return not (row.approved or getattr(row, 'imported_ipn', ''))

    def mark_symbol(self, item):
        return ('☑' if item in self.marked else '☐') if self.can_mark(item) else '—'

    def update_marks(self, changed=()):
        visible = set(self.tv.get_children())
        markable = {item for item in visible if self.can_mark(item)}
        for item in visible.intersection(changed):
            self.tv.set(item, 0, self.mark_symbol(item))
        count = len(self.marked)
        hidden = len(self.marked - visible)
        self.tv.heading(0, text='☑' if markable and markable <= self.marked else '☐')
        self.transfer_button.state(['!disabled' if count > hidden else 'disabled'])
        self.clear_button.state(['!disabled' if count else 'disabled'])
        self.mark_summary.set(
            f'{count} işaretli' + (f' · {hidden} filtre dışında' if hidden else '')
            if count else 'Tek parça için satıra sağ tıkla.'
        )

    def toggle_mark(self, item):
        if not self.busy and self.can_mark(item):
            self.marked.symmetric_difference_update({item})
            self.update_marks([item])

    def toggle_visible_marks(self):
        if self.busy:
            return
        visible = {item for item in self.tv.get_children() if self.can_mark(item)}
        if visible <= self.marked:
            self.marked.difference_update(visible)
        else:
            self.marked.update(visible)
        self.update_marks(visible)

    def clear_marks(self):
        previous = self.marked.copy()
        self.marked.clear()
        self.update_marks(previous)

    def check_click(self, event):
        item = self.tv.identify_row(event.y)
        if item and self.tv.identify_column(event.x) == '#1':
            self.tv.focus(item)
            self.tv.focus_set()
            self.toggle_mark(item)
            return 'break'

    def check_key(self, _event):
        self.toggle_mark(self.tv.focus())
        return 'break'

    def row_double_click(self, event):
        if self.tv.identify_column(event.x) == '#1':
            return 'break'
        if self.tv.identify_row(event.y):
            self.compare()

    def row_menu(self, event):
        item = self.tv.identify_row(event.y)
        if self.busy or not item or self.tv.identify_region(event.x, event.y) != 'cell':
            return
        row = self.S.rows[int(item)]
        self.tv.selection_set(item)
        self.tv.focus(item)
        menu = self.context_menu
        menu.delete(0, 'end')
        menu.add_command(label='Veritabanına aktar', command=lambda: self.open_transfer([item]),
                         state='normal' if self.can_mark(item) else 'disabled')
        menu.add_separator()
        menu.add_command(label='Karşılaştır / Eşleştir', command=lambda: Compare(self, self.S, row, self.fill))
        menu.add_command(label='Global kütüphaneler', command=lambda: GlobalBrowser(self, self.S, row, self.fill))
        menu.add_separator()
        menu.add_command(label='Bu kategoriyi göster',
                         command=lambda: self.filter_by_row(self.category_filter, self.row_category(row)))
        menu.add_command(label='Bu footprinti göster',
                         command=lambda: self.filter_by_row(self.footprint_filter, row.fid))
        if row.approved:
            menu.add_command(label='Eşleşme onayını kaldır', command=self.unapprove)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def compare(self):
        r=self.single()
        if r:Compare(self,self.S,r,self.fill)
    def deep(self):
        if not self.S or self.busy:return
        if mb.askokcancel('Geometri taraması','Farklı adlardaki eşdeğer çizimler tüm etkin global kütüphanelerde aranacak. İlk tarama birkaç dakika sürebilir. Mevcut seçimler korunur.',parent=self):
            self.start(self.S.global_index.deep,lambda msg:(self.fill(),self.status.set(msg)))
    def globals(self):
        r=self.single()
        if r:GlobalBrowser(self,self.S,r,self.fill)
    def strong(self):
        if not self.S:return
        rows=[self.S.rows[int(i)] for i in self.tv.get_children() if self.S.rows[int(i)].strong and not self.S.rows[int(i)].approved]
        if not rows:mb.showinfo('Eşleştirme','Görünür listede onay bekleyen güçlü aday yok.');return
        if mb.askokcancel('Güçlü adaylar',str(len(rows))+' görünür grup proje kopyasına bağlanmak üzere onaylansın mı?'):
            for r in rows:self.S.remember(r,r.choice)
            self.S.index();self.fill()
    def unapprove(self):
        if not self.S:return
        for r in self.selected():self.S.forget(r)
        self.S.reload();self.fill()
    def import_selected(self):
        visible = self.marked.intersection(self.tv.get_children())
        self.open_transfer(sorted(visible, key=int), hidden_count=len(self.marked - visible))

    def open_transfer(self, items, *, hidden_count=0):
        if not self.S or self.busy:
            return
        rows = [self.S.rows[int(item)] for item in items if self.can_mark(item)]
        if not rows:
            return
        session = self.S

        def submit(category, edits, copy_globals):
            def apply_fields(index, row):
                row.category = category
                if index in edits:
                    edits[index].apply(row)

            drafts = []
            for index, row in enumerate(rows):
                draft = copy(row)
                draft.data, draft.links = dict(row.data), dict(row.links)
                apply_fields(index, draft)
                drafts.append(draft)

            def review(plans):
                def confirm(indices, checked):
                    approved = {}
                    for index in indices:
                        row, plan = rows[index], plans[index]
                        apply_fields(index, row)
                        if index in checked:
                            approved[row.key] = (plan.mode, plan.ipn, plan.repair_fields, plan.conflicts)
                    outcomes = {}
                    def write(log):
                        return import_rows(session, [rows[i] for i in indices], log, skip_unavailable=True,
                                           approved=approved, copy_globals=copy_globals, result=outcomes)
                    self.start(write, lambda result: self.imported(result, len(rows), outcomes))

                self.status.set('Aktarım planı hazır.')
                ReviewDialog(self, drafts, plans, confirm)

            self.start(lambda log: plan_rows(session, drafts, copy_globals, log), review)

        TransferDialog(self, rows, session.snap.cats, submit, hidden_count=hidden_count)

    def imported(self, result, requested, outcomes):
        added, alerts, backup = result
        self.refreshcat()
        self.fill()
        reused, repaired = outcomes.get('reused', []), outcomes.get('repaired', [])
        skipped = requested - len(added) - len(reused) - len(repaired)
        summary = f'{len(added)} yeni IPN · {len(reused)} mevcut IPN · {len(repaired)} onarım.'
        if skipped:
            summary += f' {skipped} grup atlandı.'
        self.status.set(summary)
        if alerts:
            details = [summary, *(f"{', '.join(row.refs)} → {ipn}" for row, ipn in added), *alerts]
            if backup:
                details.append(f'Katalog yedeği  {backup}')
            noteview(self, 'Aktarım sonucu', '\n\n'.join(details))

    def output_project(self):
        if not self.S:return
        n=sum(bool(r.approved) for r in self.S.rows)
        if not n:mb.showinfo('Proje','Önce eşleşmeleri onaylayın veya parçaları veritabanına aktarın.');return
        parent=fd.askdirectory(title='Proje ve katalog dışındaki üst klasörü seçin',initialdir=self.S.P.root.parent)
        if not parent:return
        hybrid=self.hybrid.get()
        if mb.askokcancel('Proje kopyası',str(n)+' onaylı grup bağlanacak. Filtre dışındaki onaylar dahildir.\n\n'+('Kalanlar yerel kütüphaneye alınacak.' if hybrid else 'Kalan bağlantılar korunacak.')+'\n\nKaynak klasör kopyalanacak. KiCad’de kaydedip kapatın.\n'+str(self.S.P.root)+'\n\nDevam edilsin mi?'):
            self.start(lambda log:migrate(self.S,parent,hybrid,log),self.saved)
    def saved(self,result):
        dest,self.output,warnings=result;self.status.set('Kopya hazır • '+str(dest))
        self.report_button.state(['!disabled'])
        if mb.askyesno('İnceleme gerekli' if warnings else 'Kopya oluşturuldu',str(dest)+'\n\n'+'\n'.join(warnings[:10])+'\nNet karşılaştırması geçti. Rapor açılsın mı?'):self.report()
        if hasattr(os,'startfile'):os.startfile(str(dest))
    def report(self):
        if self.output:webbrowser.open(self.output.as_uri())
        else:mb.showinfo('Rapor','Önce proje kopyası oluşturun.')
    def csv(self):
        if not self.S:return
        f=fd.asksaveasfilename(defaultextension='.csv',initialfile='Project_Match.csv',filetypes=[('CSV','*.csv')])
        if f and f.lower().endswith('.csv'):inventory(self.S,Path(f));self.status.set('Kaydedildi • '+f)
    def notes(self):
        if self.S:noteview(self,'Tarama notları','\n'.join(self.S.notes) or 'Tarama uyarısı yok.')
    def localrepair(self):
        w=tk.Toplevel(self);w.app=App(w);w.grab_set()
    def batch(self):
        root=fd.askdirectory(title='KiCad proje arşivini seçin')
        if not root:return
        def scan(log):
            results=[]
            for p in Path(root).rglob('*.kicad_pro'):
                if any(a.endswith('-backups') or a.startswith(('.git','KPM_')) or '_KPM_' in a or '_Repaired_' in a for a in p.parts):continue
                try:
                    log(str(p));s=MatchSession(p,self.db,self.dbl,log);results.append(str(p)+' • '+str(len(s.rows))+' grup');s.close()
                except Exception as e:results.append(str(p)+' • '+str(e))
            return results
        self.start(scan,lambda z:(self.status.set('Klasör taraması tamamlandı.'),noteview(self,'Klasör taraması','\n'.join(z) or 'Proje bulunamadı.')))
    def usage(self, ipn=None):
        cat=registry_snapshot(self.db).cat
        with closing(history()) as h:
            query='SELECT project,refs,ipn,stamp FROM usage WHERE cat=?'
            params=(cat,)
            if ipn is not None:
                query+=' AND ipn=?'
                params+=(ipn,)
            rows=list(h.execute(query+' ORDER BY project,refs',params))
        w=tk.Toplevel(self);w.title('Nerede kullanılıyor? • Son yerel tarama');w.geometry('990x510')
        if ipn:
            ttk.Label(w,text=f'{ipn} · '+(f'{len(rows)} kullanım kaydı' if rows else 'Yerel tarama geçmişinde kullanım bulunamadı.'),padding=8).pack(anchor='w')
        t=bar(w);ttk.Label(t,text='IPN, proje veya referans   ').pack(side='left');query=tk.StringVar();ttk.Entry(t,textvariable=query,width=40).pack(side='left')
        table=gridview(w,['IPN / güçlü aday','Referanslar','Proje','Tarama'],[240,170,410,120])
        def fill(*_):
            table.delete(*table.get_children())
            for j,(path,refs,i,dt) in enumerate(rows):
                if norm(query.get()) in norm(path+' '+refs+' '+i):table.insert('','end',iid=str(j),values=[i or '—',refs,path,dt[:8]])
        def openrow(*_):
            if table.selection():
                p=rows[int(table.selection()[0])][0];w.destroy();self.scan(p)
        button(t,'Seçili projeyi tara',openrow,side='right');table.bind('<Double-1>',openrow);query.trace_add('write',fill);fill()
