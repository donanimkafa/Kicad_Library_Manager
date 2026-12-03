"""KiCad Manager — compare ui."""

from tkinter import messagebox as mb
from tkinter import ttk
from types import SimpleNamespace as NS
import queue
import threading
import tkinter as tk

from .catalog_data import TECH
from .common import norm
from .geometry import model_status, safe_model
from .global_index import link_summary
from .previews import render_side
from .widgets import bar, button, draw, gridview, modeltext


class GlobalBrowser:
    def __init__(self,parent,S,r,done):
        self.S=S;self.r=r;self.done=done;self.index=S.global_index;self.selected=None;self.models=[]
        w=self.w=tk.Toplevel(parent);w.title('KiCad global kütüphaneleri  •  '+', '.join(r.refs)[:90])
        w.geometry(f'{min(1120,w.winfo_screenwidth()-50)}x{min(760,w.winfo_screenheight()-90)}')
        w.transient(parent.winfo_toplevel());prior=w.grab_current();w.grab_set()
        def close():
            w.destroy()
            if prior and prior.winfo_exists():prior.grab_set()
        w.protocol('WM_DELETE_WINDOW',close)
        f=ttk.Frame(w,padding=12);f.pack(fill='both',expand=True)
        self.kind=tk.StringVar(value='sym');self.query=tk.StringVar();self.info=tk.StringVar();self.summary=tk.StringVar()
        t=bar(f)
        for k,name in [('sym','Sembol'),('fp','Footprint ve 3D')]:
            ttk.Radiobutton(t,text=name,variable=self.kind,value=k,command=lambda:self.query.set('')).pack(side='left',padx=4)
        ttk.Label(t,text='Tüm global adlarda ara').pack(side='left',padx=7)
        ttk.Entry(t,textvariable=self.query,width=35).pack(side='left')
        button(t,'Önerilen adaylar',lambda:self.query.set(''))
        self.count=tk.StringVar();ttk.Label(f,textvariable=self.count).pack(anchor='w')
        bottom=ttk.Frame(f);bottom.pack(side='bottom',fill='x')
        ttk.Label(bottom,textvariable=self.info,wraplength=990,justify='left').pack(anchor='w')
        self.modelbar=bar(bottom);self.model_query=tk.StringVar()
        ttk.Label(self.modelbar,text='3D ara  ').pack(side='left')
        ttk.Entry(self.modelbar,textvariable=self.model_query,width=20).pack(side='left',padx=3)
        self.model=ttk.Combobox(self.modelbar,state='readonly',width=50);self.model.pack(side='left',fill='x',expand=True)
        self.model_query.trace_add('write',self.show)
        button(self.modelbar,'İlk model olarak kullan',self.use_model)
        button(self.modelbar,'Model seçimini kaldır',self.reset_model)
        ttk.Label(bottom,textvariable=self.summary,foreground='#15566a',wraplength=990).pack(anchor='w',pady=4)
        t=bar(bottom);button(t,'Yeni kayıtta global bağlantıyı kullan',self.take,'KPM.TButton')
        button(t,'Bu alanı projeden kataloğa kopyala',self.reset);button(t,'Kapat',close,side='right')
        self.table=gridview(f,['Global kütüphane ve kayıt','Kontrol','3D'],[420,415,120],5)
        self.table.bind('<<TreeviewSelect>>',self.show)
        panels=ttk.Frame(f);panels.pack(fill='both',expand=True);self.can=[]
        for label in ('Projedeki çizim','Global kütüphanedeki çizim'):
            box=ttk.LabelFrame(panels,text=label);box.pack(side='left',fill='both',expand=True,padx=3)
            c=tk.Canvas(box,bg='#142d3c',height=180,width=340,highlightthickness=0);c.pack(fill='both',expand=True)
            c.bind('<Configure>',lambda e:self.paint());self.can.append(c)
        self.query.trace_add('write',self.fill);self.fill()
    def fill(self,*args):
        k=self.kind.get();r=self.r;words=norm(self.query.get()).split()
        if k=='fp':self.modelbar.pack(fill='x',before=self.modelbar.master.winfo_children()[2])
        else:self.modelbar.pack_forget()
        hits={a.ref:a for a in r.global_hits[k]}
        names=[x for x in self.index.names[k] if all(z in x.casefold() for z in words)] if words else list(hits)
        self.count.set(f'{len(self.index.names[k])} global kayıt   /   {len(names)} sonuç   •   '+('İlk 400 sonuç gösteriliyor. Aramayı daraltın.' if len(names)>400 else 'Farklı isimler için arama kutusunu kullanın.'))
        self.table.delete(*self.table.get_children())
        for key in names[:400]:
            a=hits.get(key)
            self.table.insert('','end',iid=key,values=[key,a.reason if a else 'Kontrol etmek için seçin',model_status(a.models) if a and k=='fp' else ''])
        if names:self.table.selection_set(r.links[k] if r.links[k] in names[:400] else names[0])
        self.show()
    def paint(self):
        sym=self.kind.get()=='sym'
        for canvas,node in zip(self.can,[self.r.sym if sym else self.r.fp,self.selected.node if self.selected else None]):
            draw(canvas,NS(kind='Sembol' if sym else 'Footprint',node=node))
    def show(self,*args):
        k=self.kind.get();ref=next(iter(self.table.selection()),None);r=self.r
        self.selected=a=self.index.check(r,k,ref) if ref else None
        self.models=list(r.global_models)
        if a:
            self.table.item(ref,values=[ref,a.reason,model_status(a.models) if k=='fp' else ''])
            self.info.set(a.reason+'\n'+str(a.path)+('\n3D  '+modeltext(a) if k=='fp' else ''))
            self.models=list(dict.fromkeys([p for _,p in a.models if safe_model(p)]+self.models))
        else:self.info.set('Bu adla aday bulunamadı. Üstte farklı bir ad arayabilirsiniz.')
        words=norm(self.model_query.get()).split()
        if words:
            all_models=self.models+[p for paths in self.index.model_files.values() for p in paths]
            self.models=list(dict.fromkeys(p for p in all_models if all(z in str(p).casefold() for z in words)))[:400]
        self.model.configure(values=[str(p) for p in self.models]);self.model.set(str(self.models[0]) if self.models else '')
        self.summary.set('Yeni IPN için  '+link_summary(r)+('  /  3D '+str(r.model_override) if r.model_override else ''))
        self.paint()
    def take(self):
        a=self.selected;k=self.kind.get();r=self.r
        if not a or not a.ok:
            mb.showwarning('Global bağlantı',a.reason if a else 'Bir aday seçin.',parent=self.w);return
        if k=='fp':
            if any(not p for _,p in a.models):
                mb.showwarning('3D','Bu footprint eksik model dosyasına bağlı. Yerel kopyayı kullanıp model seçebilirsiniz.',parent=self.w);return
            if (not a.models_ok or r.model_override) and not mb.askyesno('3D seçimi','Yeni katalog kaydında global footprint kendi model bağlantılarıyla kullanılacak. Özel model seçimi kaldırılacak. Devam edilsin mi?',parent=self.w):return
            r.use_fp='';r.model_override=None;r.apply_model=False
        else:r.use_symbol=''
        r.global_hits[k]=[x for x in r.global_hits[k] if x.ref!=a.ref]+[a];r.links[k]=a.ref
        self.done();self.show()
    def reset(self):
        k=self.kind.get();self.r.links[k]=''
        if k=='sym':self.r.use_symbol=''
        else:self.r.use_fp=''
        self.done();self.show()
    def use_model(self):
        j=self.model.current()
        if j<0:return
        if not mb.askyesno('3D model','İlk model yolu değişecek. Footprint yerel olarak saklanacak. Modelin ölçüsünü, yönünü ve konumunu KiCad içinde doğrulayın. Devam edilsin mi?',parent=self.w):return
        self.r.links['fp']='';self.r.use_fp='';self.r.model_override=self.models[j];self.r.apply_model=True
        self.done();self.show()
    def reset_model(self):
        self.r.model_override=None;self.r.apply_model=False;self.done();self.show()


class Compare:
    def __init__(self,parent,S,r,done):
        self.S=S;self.r=r;self.done=done;self.i='';self.images=[];self.serial=0
        w=self.w=tk.Toplevel(parent);w.title('Komponent karşılaştırma  •  '+', '.join(r.refs)[:95]);w.geometry(f'{min(1230,w.winfo_screenwidth()-50)}x{min(805,w.winfo_screenheight()-90)}');w.transient(parent.winfo_toplevel());w.grab_set()
        f=ttk.Frame(w,padding=12);f.pack(fill='both',expand=True)
        t=bar(f);ttk.Label(t,text='Katalogda ara').pack(side='left');self.search=tk.StringVar();ttk.Entry(t,textvariable=self.search,width=34).pack(side='left',padx=6)
        self.all=tk.BooleanVar(value=not bool(r.candidates));ttk.Checkbutton(t,text='Tüm kataloğu göster',variable=self.all,command=self.fill).pack(side='left')
        self.msg=tk.StringVar();bottom=ttk.Frame(f);bottom.pack(side='bottom',fill='x')
        button(bottom,'Kapat',w.destroy,side='right');button(bottom,'Bu IPN ile eşleştir',self.approve,'KPM.TButton','right')
        ttk.Label(bottom,textvariable=self.msg,wraplength=690).pack(side='left')
        self.t=gridview(f,['Aday IPN','Değer','Üretici','MPN','Kategori','Öneri nedeni'],[260,100,120,170,130,230],4)
        self.t.bind('<<TreeviewSelect>>',self.select)
        t=bar(f);self.mode=tk.StringVar(value='Sembol')
        for mode in ('Sembol','Footprint','3D Model'):
            ttk.Radiobutton(t,text=mode,variable=self.mode,value=mode,command=self.preview).pack(side='left',padx=6)
        button(t,'Global kütüphaneler',lambda:GlobalBrowser(w,S,r,done))
        button(t,'Bu alanı katalogdan al',self.take)
        button(t,'Projedekine dön',self.reset)
        ttk.Label(t,text='Solda proje  /  Sağda katalog     •     Çizimler yaklaşık ölçektedir').pack(side='right')
        t=ttk.Frame(f);t.pack(fill='both',expand=True);self.can=[]
        for _ in range(2):
            c=tk.Canvas(t,bg='#142d3c',height=220,width=390,highlightthickness=0);c.pack(side='left',fill='both',expand=True,padx=3);self.can.append(c)
        self.info=gridview(f,['Alan','Proje','Katalog'],[160,410,410],6)
        self.search.trace_add('write',lambda *_:self.fill());self.fill();w.after(160,self.preview)
    def fill(self):
        self.t.delete(*self.t.get_children());r=self.r;reasons={i:z for _,i,z in r.candidates}
        ids=list(reasons)+[i for i in self.S.snap.parts if i not in reasons and (self.all.get() or self.search.get())]
        query=norm(self.search.get()).split()
        for i in ids:
            p=self.S.snap.parts[i]
            if not all(z in norm(' '.join(map(str,p.values()))) for z in query):continue
            self.t.insert('','end',iid=i,values=[i,p['resistance'],p['maker'],p['mpn'],p['category'],reasons.get(i,'Elle seçim')])
        rows=self.t.get_children()
        if rows:self.t.selection_set(r.choice if r.choice in rows else rows[0])
        else:self.select()
    def select(self,*_):
        self.i=next(iter(self.t.selection()),'');r=self.r;a=self.S.asset(self.i) if self.i else None;p=a.data if a else {}
        self.info.delete(*self.info.get_children())
        fields=[('Sembol',r.sid,p.get('symbol','')),('Footprint',r.fid,p.get('footprint','')),('3D',modeltext(r),modeltext(a) if a else '—')]
        for k,label in [('resistance','Değer'),('maker','Üretici'),('mpn','MPN'),('lcsc','LCSC'),('mouser','Mouser'),('digikey','DigiKey'),('datasheet','Datasheet')]+[(k,k) for k in TECH]:
            if r.data.get(k) or p.get(k):fields.append((label,r.data.get(k,''),p.get(k,'')))
        if a:
            for j,label in [(0,'Pin'),(1,'Pad')]:
                left=r.geo[j] or [];right=a.geo[j] or []
                fields.insert(j,(label,str(len(left)),str(len(right))+' • '+('Aynı' if left==right and left else 'Farklı / eksik')))
            diff=self.S.diff(r,self.i);self.msg.set(' / '.join(diff) if diff else 'Çizim ve dolu alan kontrolleri geçti. Ticari uygunluğu doğrulayın.')
        else:self.msg.set('Aday yok. İsterseniz tüm katalogda arayın.')
        for row in fields:self.info.insert('','end',values=row)
        self.preview()
    def preview(self):
        self.serial+=1;serial=self.serial;self.images=[]
        for c,a in zip(self.can,[self.r,self.S.asset(self.i) if self.i else None]):
            c.delete('all')
            if not a:continue
            mode=self.mode.get()
            if mode!='3D Model':draw(c,NS(kind=mode,node=a.sym if mode=='Sembol' else a.fp));continue
            c.create_text(15,15,text='Model hazırlanıyor…',anchor='nw',fill='white')
            result=queue.Queue()
            def worker(a=a,out=result):
                try:out.put(render_side(a))
                except Exception as e:out.put(str(e))
            threading.Thread(target=worker,daemon=True).start()
            self.pollimage(c,result,serial)
    def pollimage(self,c,out,serial):
        if serial!=self.serial:return
        if out.empty():self.w.after(100,self.pollimage,c,out,serial);return
        z=out.get();c.delete('all')
        if isinstance(z,bytes):
            im=tk.PhotoImage(data=z);self.images.append(im);c.create_image(c.winfo_width()/2,c.winfo_height()/2,image=im)
        else:c.create_text(15,15,text=z[:250],width=350,anchor='nw',fill='white')
    def take(self):
        if not self.i:return
        r=self.r;a=self.S.asset(self.i);mode=self.mode.get()
        if mode=='Sembol':
            if not a.sym or not a.geo[0] or a.geo[0]!=r.geo[0] or a.geo[2]!=r.geo[2]:
                mb.showwarning('Sembol','Pinler veya çizim farklı. Otomatik değişim yapılmadı.',parent=self.w);return
            r.use_symbol=self.i;r.links['sym']=''
        elif mode=='Footprint':
            if not a.fp or not a.geo[1] or a.geo[1]!=r.geo[1] or a.geo[3]!=r.geo[3]:
                mb.showwarning('Footprint','Padler veya çizim farklı. Otomatik değişim yapılmadı.',parent=self.w);return
            r.use_fp=self.i;r.links['fp']=''
        else:
            path=next((p for _,p in a.models if safe_model(p)),None)
            if not path:mb.showwarning('3D','Erişilebilir model yok.',parent=self.w);return
            r.model_override=path;r.apply_model=True;r.links['fp']=''
        self.done();self.msg.set(mode+' seçildi • '+self.i+(' • Proje kopyasında ilk model yolu güncellenir.' if mode=='3D Model' else ' • Yeni kayıt aktarımında kullanılır.'))
    def reset(self):
        mode=self.mode.get()
        if mode=='Sembol':self.r.use_symbol='';self.r.links['sym']=''
        elif mode=='Footprint':self.r.use_fp='';self.r.links['fp']=''
        else:self.r.model_override=None;self.r.apply_model=False
        self.done();self.select()
    def approve(self):
        if not self.i:return
        try:self.S.remember(self.r,self.i);self.S.index();self.done();self.w.destroy()
        except Exception as e:mb.showwarning('Eşleştirme',str(e),parent=self.w)
