"""KiCad Manager — app."""

from pathlib import Path
from tkinter import filedialog as fd
from tkinter import messagebox as mb
from tkinter import ttk
import json
import tkinter as tk
import traceback

from .common import APP_DIR, HOME, kid, read
from .library_tables import env_for, expand
from .storage_layout import CENTRAL_DIR
from .sexpr import ch, parse, v
from .widgets import bar, button


def suggestions():
    result=[];base=APP_DIR
    if (base/'kataloglar.local.json').exists() or (base/'KiCad_Parca_Katalogu/parts.sqlite').exists() or (base/CENTRAL_DIR/'parts.sqlite').exists():result.append(base)
    try:
        env,cfg=env_for(base,kid())
        for a in ch(parse(read(cfg/'sym-lib-table')),'lib'):
            if v(a,'type')!='Database':continue
            path=expand(v(a,'uri'),env,base).parent
            if (path.parent/'kataloglar.local.json').exists():result.append(path.parent)
            elif (path/'parts.sqlite').exists():result.append(path)
    except Exception:pass
    return list(dict.fromkeys(str(p) for p in result if p.is_dir()))


def launch():
    win=tk.Tk();win.withdraw()
    win.report_callback_exception=lambda t,e,b:mb.showerror('KiCad Manager',str(e) or ''.join(traceback.format_exception(t,e,b))[-1400:],parent=win)
    def start(p):
        try:
            from .catalog_store import openbase
            from .main_window import CategoryWindow

            db,dbl,reg=openbase(Path(p))
            for w in win.winfo_children():w.destroy()
            CategoryWindow(win,db,dbl,reg);win.deiconify();return True
        except Exception as e:mb.showerror('Katalog açılamadı',str(e));return False
    bundled=APP_DIR
    if (bundled/'KURULUM.txt').is_file() and any((bundled/name/'parts.sqlite').is_file() for name in (CENTRAL_DIR,'KiCad_Parca_Katalogu')) and start(bundled):
        win.mainloop();return
    try:
        p=Path(json.loads(read(HOME/'last.json'))['base'])
        if p.is_dir() and ((p/'kataloglar.local.json').exists() or (p/'parts.sqlite').exists()) and start(p):
            win.mainloop();return
    except (OSError,ValueError,KeyError):pass
    win.title('KiCad Library & Project Manager  •  V2.9.0 Beta 1');win.geometry('730x340')
    f=ttk.Frame(win,padding=25);f.pack(fill='both',expand=True)
    ttk.Label(f,text='Hangi katalogla çalışalım?',font=('Segoe UI',17,'bold'),foreground='#15455b').pack(anchor='w')
    ttk.Label(f,text='Ana çalışma klasörünü veya mevcut katalog klasörünü seçin. Program KiCad_Kutuphane klasörünü kullanır.',wraplength=640).pack(anchor='w',pady=10)
    opts=suggestions();choice=tk.StringVar(value=opts[0] if opts else '')
    ttk.Combobox(f,textvariable=choice,values=opts).pack(fill='x',ipady=5)
    def browse():
        p=fd.askdirectory(title='Katalog veya yeni çalışma klasörünü seçin')
        if p:choice.set(p)
    def go():
        path=Path(choice.get()).expanduser()
        if not choice.get() or not path.is_dir():mb.showwarning('Klasör','Geçerli bir klasör seçin.');return
        if not any((path/n).exists() for n in ['kataloglar.local.json','parts.sqlite','KiCad_Parca_Katalogu/parts.sqlite',f'{CENTRAL_DIR}/parts.sqlite']):
            if not mb.askyesno('Yeni katalog','Bu dizinde mevcut katalog bulunamadı. Yeni boş bir katalog oluşturulsun mu?'):return
        start(path)
    t=bar(f);button(t,'Klasör seç',browse);button(t,'Kataloğu aç',go,side='right')
    ttk.Label(f,text='Mevcut katalog ilk açılışta KiCad_Kutuphane içine kopyalanır. Sonraki değişiklikler bu merkezde saklanır.',wraplength=635).pack(anchor='w',pady=10)
    win.deiconify();win.mainloop()
