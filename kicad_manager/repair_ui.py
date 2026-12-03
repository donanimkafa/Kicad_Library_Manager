"""KiCad Manager — repair ui."""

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

from .common import kid
from .project_files import Project
from .project_repair import HEAD, csvout, repair
from .widgets import draw


HELP="""1   Proje seç
.kicad_pro dosyasını açın. Aynı adlı şema, alt sayfalar ve PCB taranır. Alt sayfalar proje klasöründe olmalıdır. Eski .sch dosyalarını önce KiCad ile dönüştürün.

2   Kurtarılacakları belirleyin
Her sembol satırı bir sayfadaki ortak tanımı, her footprint satırı bir PCB yerleşimini gösterir. Çift tıklama veya boşluk tuşu seçimi değiştirir. Çoklu seçim için Ctrl ve Shift kullanın. Filtre seçimi silmez.

Bulundu, isim ve yolun mevcut olduğunu belirtir. Geometri eşitliği anlamına gelmez. Database gibi dinamik kayıtlar belirsiz görünür. Gömülü verisi olmayan sembol kurtarılamaz. Toplu seçim yalnızca görünen satırları etkiler.

3   Modeller
Mevcut model dosyaları seçili footprintlerle birlikte kopyalanabilir. Kayıp dosyayı elle gösterin. Aynı eski yolu kullanan satırlara uygulayabilirsiniz. Dönüş, ölçek ve konum korunur. Gömülü model bağlantılarının bağımsız kütüphanede çalışmasını ayrıca kontrol edin. Çizim yaklaşık pin veya pad görünümüdür. Çok birimli sembollerde birimler üst üste görünebilir.

4   Onarılmış kopya
Önce KiCad'de kaydedip projeyi kapatın. Projeye özel bir kaynak klasör kullanın. Klasör içeriği, yedekler, geçici dosyalar, bağlantılar ve Git geçmişi hariç kopyalanır. Başka projeler aynı klasördeyse onların dosyaları da kopyalanır. Yalnızca seçilen proje işlenir.

Recovered klasöründe yeni yerel kütüphaneler ve Report altında raporlar bulunur. Kaynak dosyalara ve genel kütüphanelere yazılmaz. Seçilmeyen bağımlılıklar ve harici yollar taşınabilir olmayabilir. Şema ve PCB atamaları çelişirse raporu inceleyin. Dosyaları KiCad 10 ile açın.

Bu sürüm çevrimdışı çalışır. Şirket veritabanına yazmaz. Raporu ve ERC/DRC bulgularını kontrol etmeden üretime geçmeyin."""


class App:
    def __init__(self,r):
        self.r=r; self.P=None; self.busy=False; self.queue=queue.Queue(); self.last=None; self.order=None; self.rev=False
        r.title('KiCad Project Repair   •   1.0'); r.geometry('%dx%d'%(min(1460,r.winfo_screenwidth()-60),min(850,r.winfo_screenheight()-100))); r.minsize(930,590)
        r.configure(bg='#f0f4f6'); r.protocol('WM_DELETE_WINDOW',self.close)
        style=ttk.Style(); style.theme_use('clam')
        style.configure('.',font=('Segoe UI',10),background='#f0f4f6',foreground='#193846')
        style.configure('TButton',padding=(11,7),background='#ffffff',bordercolor='#c4d0d6')
        style.configure('Go.TButton',background='#00796e',foreground='white',font=('Segoe UI',10,'bold'))
        style.map('Go.TButton',background=[('active','#00665c')])
        style.configure('Treeview',rowheight=31,background='white',fieldbackground='white',borderwidth=0)
        style.configure('Treeview.Heading',padding=7,font=('Segoe UI',9,'bold'),background='#e2eaee')
        style.map('Treeview',background=[('selected','#196682')],foreground=[('selected','white')])
        self.bin=tk.StringVar(value=str(kid())); self.search=tk.StringVar(); self.filter=tk.StringVar(value='Tümü')
        self.models=tk.BooleanVar(value=True); self.verify=tk.BooleanVar(value=True)
        self.msg=tk.StringVar(value='Başlamak için bir KiCad projesi seçin.'); self.summary=tk.StringVar(value='Proje seçilmedi')
        bar=tk.Frame(r,bg='#123140',padx=18,pady=12); bar.pack(fill='x')
        tk.Label(bar,text='KiCad  /  Project Repair',font=('Segoe UI',17,'bold'),fg='white',bg='#123140').pack(side='left')
        def btn(p,t,cmd,side='left',go=False):
            b=ttk.Button(p,text=t,command=cmd,style='Go.TButton' if go else 'TButton'); b.pack(side=side,padx=3); return b
        btn(bar,'Yardım',self.help,'right'); btn(bar,'KiCad yolu',self.setbin,'right'); btn(bar,'Proje seç ve tara',self.choose,'right',True)
        body=ttk.Frame(r,padding=(16,10)); body.pack(fill='both',expand=True)
        self.title=ttk.Label(body,text='Şema ve PCB kütüphanelerini kurtar',font=('Segoe UI',13,'bold')); self.title.pack(anchor='w')
        ttk.Label(body,textvariable=self.summary).pack(anchor='w',pady=(3,10))
        top=ttk.Frame(body); top.pack(fill='x',pady=(0,10))
        ttk.Label(top,text='Ara  ').pack(side='left'); ttk.Entry(top,textvariable=self.search,width=24).pack(side='left',ipady=4)
        ttk.Combobox(top,textvariable=self.filter,state='readonly',width=17,values=['Tümü','Eksik bağlantı','Belirsiz','Semboller','Footprintler','Eksik 3D','Kurtarılacaklar']).pack(side='left',padx=7,ipady=3)
        btn(top,'Görünenleri ekle',lambda:self.mark(True,True)); btn(top,'Görünenleri çıkar',lambda:self.mark(False,True)); btn(top,'CSV al',self.savecsv,'right')
        foot=ttk.Frame(body); foot.pack(side='bottom',fill='x',pady=(7,0))
        btn(foot,'Onarılmış kopya oluştur',self.save,'right',True); btn(foot,'Raporu aç',self.openreport,'right')
        ttk.Checkbutton(foot,text='3D dosyalarını kopyala',variable=self.models).pack(side='left')
        ttk.Checkbutton(foot,text='ERC / DRC ve net kontrolü',variable=self.verify).pack(side='left',padx=8)
        self.progress=ttk.Progressbar(body,mode='indeterminate',length=100); self.progress.pack(side='bottom',fill='x',pady=3)
        ttk.Label(body,textvariable=self.msg).pack(side='bottom',anchor='w')
        pane=ttk.Panedwindow(body,orient='horizontal'); pane.pack(fill='both',expand=True)
        left=ttk.Frame(pane); right=ttk.Frame(pane,padding=(12,0,0,0),width=305); pane.add(left,weight=5); pane.add(right,weight=1)
        r.after_idle(lambda: pane.sashpos(0,max(540,pane.winfo_width()-315)) if pane.winfo_width()>700 else None)
        right.pack_propagate(False)
        self.tv=t=ttk.Treeview(left,columns=list(range(7)),show='headings',selectmode='extended')
        for i,width in enumerate([64,86,105,230,125,90,180]):
            t.heading(i,text=HEAD[i],command=lambda j=i:self.sort(j)); t.column(i,width=width,minwidth=55,stretch=i in (2,3,6))
        sy=ttk.Scrollbar(left,command=t.yview); sx=ttk.Scrollbar(left,orient='horizontal',command=t.xview)
        t.configure(yscrollcommand=sy.set,xscrollcommand=sx.set); sy.pack(side='right',fill='y'); sx.pack(side='bottom',fill='x'); t.pack(fill='both',expand=True)
        t.tag_configure('missing',foreground='#9a460e'); t.tag_configure('on',background='#e2f4ef'); t.tag_configure('off',foreground='#8c3545')
        t.bind('<<TreeviewSelect>>',self.detail); t.bind('<Double-1>',lambda e:self.mark(None) if t.identify_row(e.y) else None)
        t.bind('<space>',lambda e:(self.mark(None),'break')[1])
        self.caption=ttk.Label(right,text='Parça ayrıntısı',font=('Segoe UI',12,'bold')); self.caption.pack(anchor='w',pady=(0,6))
        self.canvas=tk.Canvas(right,bg='#152f40',height=185,highlightthickness=0); self.canvas.pack(fill='both',expand=True); self.canvas.bind('<Configure>',lambda e:draw(self.canvas,self.current()))
        ttk.Label(right,text='Yaklaşık pin / pad görünümü',font=('Segoe UI',9)).pack(anchor='w')
        self.detailbox=tk.Text(right,height=7,width=25,wrap='word',font=('Segoe UI',10),relief='flat',padx=7,pady=6); self.detailbox.pack(fill='both',expand=True,pady=5)
        b=ttk.Frame(right); b.pack(fill='x'); btn(b,'Ekle / çıkar',lambda:self.mark(None)); btn(b,'3D dosyası seç',self.model)
        self.search.trace_add('write',self.refresh); self.filter.trace_add('write',self.refresh)
        r.after(100,self.poll)
    def close(self):
        if self.busy: mb.showinfo('İşlem sürüyor','İşlemin tamamlanmasını bekleyin.'); return
        self.r.destroy()
    def help(self):
        w=tk.Toplevel(self.r); w.title('Kullanım'); a=tk.Text(w,wrap='word',width=85,height=30,padx=16,pady=12,font=('Segoe UI',10)); a.pack(fill='both',expand=True); a.insert('1.0',HELP); a.config(state='disabled')
    def setbin(self):
        if self.busy: return
        f=fd.askopenfilename(title='KiCad 10 kicad-cli.exe dosyasını seçin',initialdir=self.bin.get(),filetypes=[('KiCad CLI','kicad-cli.exe')])
        if f: self.bin.set(str(Path(f).parent)); self.msg.set('KiCad yolu değişti. Projeyi yeniden seçin.'); self.P=None; self.refresh()
    def task(self,fn,done):
        self.busy=True; self.progress.start(12)
        def worker():
            try:
                result=fn(lambda s:self.queue.put(('log',s)))
                self.queue.put(('done',(done,result)))
            except Exception as e: self.queue.put(('error',str(e) or traceback.format_exc()))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                typ,data=self.queue.get_nowait()
                if typ=='log': self.msg.set(data); continue
                self.busy=False; self.progress.stop()
                if typ=='error': self.msg.set('İşlem tamamlanamadı.'); mb.showerror('İşlem tamamlanamadı',data[:2200])
                else: data[0](data[1])
        except queue.Empty: pass
        finally: self.r.after(110,self.poll)
    def choose(self):
        if self.busy: return
        f=fd.askopenfilename(title='Ana proje dosyasını seçin',filetypes=[('KiCad','*.kicad_pro *.kicad_sch *.kicad_pcb')])
        if not f: return
        bin=self.bin.get(); self.task(lambda log:Project(f,bin,log),self.loaded)
    def loaded(self,P):
        self.P=P; self.last=None; self.title.config(text=P.file.name); self.filter.set('Tümü'); self.search.set(''); self.refresh()
        self.msg.set('Kurtarılabilen eksik bağlantılar seçildi. Çift tıklayarak veya boşluk tuşuyla seçimleri değiştirin.')
        if P.notes: mb.showwarning('Tarama notları','\n'.join(P.notes)[:1200])
    def current(self):
        ids=self.tv.selection()
        return self.P.items[int(ids[0])] if self.P and ids and int(ids[0])<len(self.P.items) else None
    def detail(self,*args):
        x=self.current(); draw(self.canvas,x); self.caption.config(text=x.kind if x else 'Parça ayrıntısı')
        s='Tablodan bir satır seçin.'
        if x:
            s=x.id+'\n'+x.file.name+'  •  '+x.state+'\n'+x.refs+'\n'+x.info
            for old,p in x.models: s+='\n\n3D  '+old+'\n'+str(p or 'Dosya doğrulanmadı')
            if x.target: s+='\n\nYeni bağlantı  '+x.target
        a=self.detailbox; a.config(state='normal'); a.delete('1.0','end'); a.insert('1.0',s); a.config(state='disabled')
    def sort(self,i):
        self.rev=self.order==i and not self.rev; self.order=i; self.refresh()
    def refresh(self,*args):
        t=self.tv; sel=t.selection(); pos=t.yview()[0]; t.delete(*t.get_children())
        if not self.P: self.detail(); self.summary.set('Proje seçilmedi'); return
        items=self.P.items; query=self.search.get().casefold().split(); f=self.filter.get(); rows=[]
        for i,x in enumerate(items):
            missing=x.state!='Bulundu' and not x.state.startswith('Belirsiz')
            ok={'Tümü':True,'Eksik bağlantı':missing,'Belirsiz':x.state.startswith('Belirsiz'),'Semboller':x.kind=='Sembol','Footprintler':x.kind=='Footprint','Eksik 3D':'eksik' in x.modelstate(),'Kurtarılacaklar':x.on}[f]
            vals=x.row()[:7]
            if ok and all(word in ' '.join(vals).casefold() for word in query): rows.append((str(i),vals,('on' if x.on else '', 'off' if not x.node else 'missing' if missing else '')))
        if self.order is not None: rows.sort(key=lambda a:a[1][self.order].casefold(),reverse=self.rev)
        for i,vals,tags in rows: t.insert('','end',iid=i,values=vals,tags=tuple(filter(bool,tags)))
        keep=[i for i in sel if t.exists(i)]
        if keep: t.selection_set(keep); t.yview_moveto(pos)
        elif rows: t.selection_set(rows[0][0])
        self.summary.set('   •   '.join([str(sum(x.kind=='Sembol' for x in items))+' sembol satırı',str(sum(x.kind=='Footprint' for x in items))+' PCB yerleşimi',str(sum('eksik' in x.modelstate() for x in items))+' eksik modelli',str(len(rows))+' görünür',str(sum(x.on for x in items))+' kurtarılacak']))
        self.detail()
    def mark(self,val,allrows=False):
        if self.busy or not self.P: return
        for i in (self.tv.get_children() if allrows else self.tv.selection()):
            x=self.P.items[int(i)]; x.on=bool(x.node) and (not x.on if val is None else val)
        self.refresh()
    def model(self):
        x=self.current()
        if self.busy or not x: return
        if not x.models: mb.showinfo('Model','Mevcut bir model yolunu değiştirmek için model bağlantısı bulunan bir footprint seçin.'); return
        for pair in x.models:
            old=pair[0]
            f=fd.askopenfilename(title='Model seçin • '+old,filetypes=[('3D','*.step *.stp *.wrl *.glb *.iges *.igs *.stpz *.stl')])
            if not f: continue
            matches=[(a,b) for a in self.P.items for b in a.models if b[0]==old]
            if len(matches)>1 and not mb.askyesno('Aynı yol',str(len(matches))+' yerleşimde aynı model yolu var. Tümüne uygulansın mı?\nHayır seçerseniz yalnız bu satır değişir.'): matches=[(x,pair)]
            for a,b in matches: b[1]=Path(f); a.on=True
            self.models.set(True)
        self.refresh()
    def savecsv(self):
        if self.busy or not self.P: return
        f=fd.asksaveasfilename(defaultextension='.csv',initialfile='KiCad_Inventory.csv',filetypes=[('CSV','*.csv')])
        if f and Path(f).suffix.lower()!='.csv': mb.showerror('CSV','Dosya uzantısı .csv olmalıdır.'); return
        if f: csvout(Path(f),self.P.items); self.msg.set('CSV kaydedildi • '+f)
    def save(self):
        if self.busy or not self.P: return
        P=self.P; n=sum(x.on for x in P.items)
        if not n: mb.showinfo('Seçim','Kurtarılacak satırları çift tıklayarak ekleyin. Tümünü almak için Tümü filtresinde Görünenleri ekle seçeneğini kullanın.'); return
        parent=fd.askdirectory(title='Yeni proje klasörünün oluşturulacağı üst dizini seçin',initialdir=str(P.root.parent))
        if not parent: return
        if not mb.askokcancel('Onarılmış kopya',str(n)+' satır kurtarılacak. Filtre dışında kalan seçimler de işlenir.\n\nKaynak klasör içeriği kopyalanacak\n'+str(P.root)+'\n\nHedef üst dizin\n'+parent+'\n\nKiCad’de değişiklikleri kaydedip projeyi kapatın. Devam edilsin mi?'): return
        models=self.models.get(); verify=self.verify.get()
        self.task(lambda log:repair(P,parent,models,verify,log),self.saved)
    def saved(self,result):
        dest,self.last,notes=result; self.refresh(); self.msg.set('Kopya oluşturuldu • '+str(dest))
        brief=[a for a in notes if 'toplam' in a or 'kaydedildi' in a or 'arttı' in a or 'eşleşmeyen' in a]
        if mb.askyesno('Kopya oluşturuldu',str(dest)+'\n\n'+'\n'.join(brief)[:650]+'\n\nEksikleri ve kontrol sonuçlarını görmek için rapor açılsın mı?'): self.openreport()
        if hasattr(os,'startfile'): os.startfile(str(dest))
    def openreport(self):
        if self.last: webbrowser.open(self.last.as_uri())
        else: mb.showinfo('Rapor','Onarımdan sonra rapor burada açılır.')
